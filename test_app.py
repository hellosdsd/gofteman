"""Tests for gofteman (patched behaviour).

These tests are part of the patch: after applying it to ``main``, run

    pip install -r requirements.txt pytest
    python -m pytest test_app.py -v

The test admin account is injected through environment variables before
the app is imported, so no real credentials or ``instance/admin.json``
are needed. Every test cleans up the rows/files it creates, using
journal numbers in the 9876xx range, so the real content is untouched.
"""

import datetime
import io
import os
import re

os.environ.setdefault("GOFTEMAN_ADMIN_USERNAME", "test-admin")
os.environ.setdefault("GOFTEMAN_ADMIN_PASSWORD", "test-admin-code-123")
os.environ.setdefault("GOFTEMAN_SECRET_KEY", "test-only-secret-key")

import pytest

from app import Important_Text, Journal, Text, app, db

ADMIN_USERNAME = "test-admin"
ADMIN_CODE = "test-admin-code-123"

NUM_READ = 987660
NUM_ADD = 987661
NUM_NO_COVER = 987662

PNG_BYTES = bytes.fromhex(
    "89504e470d0a1a0a0000000d4948445200000001000000010806000000"
    "1f15c4890000000a49444154789c6360000000020001e221bc330000"
    "000049454e44ae426082"
)


def _remove_journal(number):
    with app.app_context():
        journal = Journal.query.filter_by(number_journal=number).first()
        if journal is not None:
            journal_id = journal.id
            db.session.delete(journal)  # cascades to texts/important texts
            db.session.commit()
            cover = os.path.join("journals", "covers", f"cover{journal_id}.png")
            if os.path.exists(cover):
                os.remove(cover)


def _csrf(html):
    match = re.search(r'name="csrf_token" value="([^"]+)"', html)
    assert match, "expected a CSRF token in the page"
    return match.group(1)


@pytest.fixture()
def client():
    app.config.update(TESTING=True)
    with app.test_client() as test_client:
        yield test_client


@pytest.fixture()
def auth_client(client):
    token = _csrf(client.get("/admin_login").get_data(as_text=True))
    response = client.post(
        "/admin_login",
        data={"username": ADMIN_USERNAME, "auth_code": ADMIN_CODE, "csrf_token": token},
    )
    assert response.status_code == 302
    return client


@pytest.fixture()
def sample_journal():
    """A journal with one subtitled text and one important text."""
    _remove_journal(NUM_READ)
    with app.app_context():
        journal = Journal(
            name_journal="Test Journal",
            number_journal=NUM_READ,
            date=datetime.datetime.now(),
        )
        db.session.add(journal)
        db.session.commit()
        journal_id = journal.id
        db.session.add(
            Text(
                subject_text="Test Subject",
                sub_subject_text="Test Subtitle",
                writer_text="Test Writer",
                main_text="Test body text.",
                journal_id=journal_id,
            )
        )
        db.session.add(
            Important_Text(small_text="Important test quote.", journal_id=journal_id)
        )
        db.session.commit()
    yield journal_id
    _remove_journal(NUM_READ)


# ---------------------------------------------------------------------------
# Public pages
# ---------------------------------------------------------------------------

def test_homepage_shows_important_texts(client, sample_journal):
    response = client.get("/")
    assert response.status_code == 200
    assert "Important test quote." in response.get_data(as_text=True)


def test_mahnameh_and_mahname_alias_list_journal(client, sample_journal):
    for url in ("/mahnameh", "/mahname"):
        response = client.get(url)
        assert response.status_code == 200
        assert "Test Journal" in response.get_data(as_text=True)


def test_journal_page_shows_subtitle_and_text(client, sample_journal):
    response = client.get(f"/journal/{sample_journal}")
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert "Test Subject" in html
    assert "Test Subtitle" in html
    assert "Test Writer" in html
    assert "Test body text." in html


def test_missing_journal_is_404_not_500(client):
    assert client.get("/journal/99999999").status_code == 404


# ---------------------------------------------------------------------------
# Authentication and CSRF
# ---------------------------------------------------------------------------

def test_admin_requires_login(client):
    response = client.get("/admin")
    assert response.status_code == 302
    assert "/admin_login" in response.headers["Location"]
    assert client.get("/admin/show_journal").status_code == 302


def test_login_rejects_wrong_code_and_accepts_correct_one(client):
    token = _csrf(client.get("/admin_login").get_data(as_text=True))
    response = client.post(
        "/admin_login",
        data={"username": ADMIN_USERNAME, "auth_code": "wrong", "csrf_token": token},
    )
    assert response.status_code == 401

    token = _csrf(client.get("/admin_login").get_data(as_text=True))
    response = client.post(
        "/admin_login",
        data={"username": ADMIN_USERNAME, "auth_code": ADMIN_CODE, "csrf_token": token},
    )
    assert response.status_code == 302
    assert client.get("/admin").status_code == 200


def test_post_without_csrf_token_is_rejected(auth_client):
    assert auth_client.post("/admin/add_journal", data={"name": "x", "number": "1"}).status_code == 400


def test_logout_locks_admin_again(auth_client):
    auth_client.get("/admin_logout")
    assert auth_client.get("/admin").status_code == 302


# ---------------------------------------------------------------------------
# Journals and texts (admin)
# ---------------------------------------------------------------------------

def test_add_edit_and_delete_journal(auth_client):
    _remove_journal(NUM_ADD)
    try:
        token = _csrf(auth_client.get("/admin/add_journal").get_data(as_text=True))
        response = auth_client.post(
            "/admin/add_journal",
            data={
                "name": "Uploaded Journal",
                "number": str(NUM_ADD),
                "file": (io.BytesIO(PNG_BYTES), "cover.png"),
                "csrf_token": token,
            },
            content_type="multipart/form-data",
        )
        assert response.status_code == 302

        with app.app_context():
            journal = Journal.query.filter_by(number_journal=NUM_ADD).first()
            assert journal is not None
            assert journal.date is not None
            journal_id = journal.id

        assert auth_client.get(f"/cover/{journal_id}").status_code == 200

        # A duplicate number is a friendly 400, not a 500.
        token = _csrf(auth_client.get("/admin/add_journal").get_data(as_text=True))
        response = auth_client.post(
            "/admin/add_journal",
            data={"name": "Duplicate", "number": str(NUM_ADD), "csrf_token": token},
            content_type="multipart/form-data",
        )
        assert response.status_code == 400

        # Regression test for the version-5 bug: editing a journal's
        # name/number must actually be saved.
        token = _csrf(auth_client.get(f"/admin/eddit_journal/{journal_id}").get_data(as_text=True))
        response = auth_client.post(
            f"/admin/eddit_journal/{journal_id}",
            data={"name": "Renamed Journal", "number": str(NUM_ADD), "csrf_token": token},
            content_type="multipart/form-data",
        )
        assert response.status_code == 302
        with app.app_context():
            assert db.session.get(Journal, journal_id).name_journal == "Renamed Journal"

        # Deleting is POST-only...
        assert auth_client.get(f"/admin/delete_journal/{journal_id}").status_code == 405

        # ...and removes its texts and important texts with it.
        with app.app_context():
            journal = db.session.get(Journal, journal_id)
            db.session.add(Text(subject_text="Child", writer_text="W", main_text="B", journal_id=journal_id))
            db.session.add(Important_Text(small_text="Child quote", journal_id=journal_id))
            db.session.commit()

        token = _csrf(auth_client.get("/admin/show_journal").get_data(as_text=True))
        response = auth_client.post(f"/admin/delete_journal/{journal_id}", data={"csrf_token": token})
        assert response.status_code == 302
        with app.app_context():
            assert db.session.get(Journal, journal_id) is None
            assert Text.query.filter_by(journal_id=journal_id).count() == 0
            assert Important_Text.query.filter_by(journal_id=journal_id).count() == 0
    finally:
        _remove_journal(NUM_ADD)


def test_delete_journal_without_cover_still_works(auth_client):
    _remove_journal(NUM_NO_COVER)
    try:
        token = _csrf(auth_client.get("/admin/add_journal").get_data(as_text=True))
        response = auth_client.post(
            "/admin/add_journal",
            data={
                "name": "No Cover Journal",
                "number": str(NUM_NO_COVER),
                "file": (io.BytesIO(b""), ""),
                "csrf_token": token,
            },
            content_type="multipart/form-data",
        )
        assert response.status_code == 302
        with app.app_context():
            journal_id = Journal.query.filter_by(number_journal=NUM_NO_COVER).first().id

        token = _csrf(auth_client.get("/admin/show_journal").get_data(as_text=True))
        response = auth_client.post(f"/admin/delete_journal/{journal_id}", data={"csrf_token": token})
        assert response.status_code == 302
        with app.app_context():
            assert db.session.get(Journal, journal_id) is None
    finally:
        _remove_journal(NUM_NO_COVER)


def test_add_and_edit_text_with_subtitle(auth_client, sample_journal):
    token = _csrf(auth_client.get(f"/admin/add_text/{sample_journal}").get_data(as_text=True))
    response = auth_client.post(
        f"/admin/add_text/{sample_journal}",
        data={
            "subject_text": "Added Subject",
            "sub_subject_text": "Added Subtitle",
            "writer_text": "Added Writer",
            "main_text": "Added body.",
            "csrf_token": token,
        },
    )
    assert response.status_code == 302

    with app.app_context():
        text = Text.query.filter_by(subject_text="Added Subject").first()
        assert text is not None
        assert text.sub_subject_text == "Added Subtitle"
        text_id = text.id

    token = _csrf(auth_client.get(f"/admin/eddit_text/{text_id}").get_data(as_text=True))
    response = auth_client.post(
        f"/admin/eddit_text/{text_id}",
        data={
            "subject_text": "Added Subject",
            "sub_subject_text": "Edited Subtitle",
            "writer_text": "Added Writer",
            "main_text": "Added body.",
            "csrf_token": token,
        },
    )
    assert response.status_code == 302
    with app.app_context():
        assert db.session.get(Text, text_id).sub_subject_text == "Edited Subtitle"
        db.session.delete(db.session.get(Text, text_id))
        db.session.commit()


# ---------------------------------------------------------------------------
# Important texts (admin)
# ---------------------------------------------------------------------------

def test_important_text_lifecycle(auth_client, sample_journal):
    # Regression test for the version-5 bug: a GET must not create a row.
    with app.app_context():
        before = Important_Text.query.count()
    assert auth_client.get("/admin/add_change_important_text").status_code == 405
    with app.app_context():
        assert Important_Text.query.count() == before

    token = _csrf(auth_client.get("/admin/show_important_texts").get_data(as_text=True))
    response = auth_client.post(
        "/admin/add_change_important_text",
        data={"small_text": "Brand new quote", "journal_id": str(sample_journal), "csrf_token": token},
    )
    assert response.status_code == 302
    with app.app_context():
        quote = Important_Text.query.filter_by(small_text="Brand new quote").first()
        assert quote is not None
        quote_id = quote.id

    token = _csrf(auth_client.get("/admin/show_important_texts").get_data(as_text=True))
    response = auth_client.post(
        "/admin/add_change_important_text",
        data={
            "id": str(quote_id),
            "small_text": "Edited quote",
            "journal_id": str(sample_journal),
            "csrf_token": token,
        },
    )
    assert response.status_code == 302
    with app.app_context():
        assert db.session.get(Important_Text, quote_id).small_text == "Edited quote"

    token = _csrf(auth_client.get("/admin/show_important_texts").get_data(as_text=True))
    response = auth_client.post(f"/admin/delete_important_text/{quote_id}", data={"csrf_token": token})
    assert response.status_code == 302
    with app.app_context():
        assert db.session.get(Important_Text, quote_id) is None


def test_important_text_rejects_empty_text_and_unknown_journal(auth_client, sample_journal):
    token = _csrf(auth_client.get("/admin/show_important_texts").get_data(as_text=True))
    with app.app_context():
        before = Important_Text.query.count()
    auth_client.post(
        "/admin/add_change_important_text",
        data={"small_text": "   ", "journal_id": str(sample_journal), "csrf_token": token},
    )
    auth_client.post(
        "/admin/add_change_important_text",
        data={"small_text": "Orphan quote", "journal_id": "99999999", "csrf_token": token},
    )
    with app.app_context():
        assert Important_Text.query.count() == before
