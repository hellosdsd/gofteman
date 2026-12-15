(() => {
    const nav = document.querySelector('[data-nav]');
    const moreToggle = document.querySelector('[data-nav-more-toggle]');
    const dropdown = document.getElementById('site-nav-more-dropdown');

    if (nav && moreToggle && dropdown) {
        function setDropdownOpen(open, restoreFocus = false) {
            dropdown.hidden = !open;
            moreToggle.setAttribute('aria-expanded', String(open));
            if (restoreFocus) moreToggle.focus();
        }

        moreToggle.addEventListener('click', () => {
            setDropdownOpen(dropdown.hidden);
        });

        document.addEventListener('click', event => {
            if (dropdown.hidden) return;
            if (!dropdown.contains(event.target) && !moreToggle.contains(event.target)) {
                setDropdownOpen(false);
            }
        });

        document.addEventListener('keydown', event => {
            if (event.key === 'Escape' && !dropdown.hidden) {
                setDropdownOpen(false, true);
            }
        });

        dropdown.querySelectorAll('a').forEach(link => {
            link.addEventListener('click', () => setDropdownOpen(false));
        });

        const wideViewport = window.matchMedia('(min-width: 781px)');
        const closeOnWideViewport = event => {
            if (event.matches) setDropdownOpen(false);
        };
        if (wideViewport.addEventListener) wideViewport.addEventListener('change', closeOnWideViewport);
        else wideViewport.addListener(closeOnWideViewport);
    }

    if ('IntersectionObserver' in window && nav) {
        const sentinel = document.createElement('div');
        sentinel.setAttribute('aria-hidden', 'true');
        sentinel.style.height = '1px';
        sentinel.style.marginBottom = '-1px';
        nav.parentNode.insertBefore(sentinel, nav);

        new IntersectionObserver(entries => {
            nav.classList.toggle('is-stuck', !entries[0].isIntersecting);
        }, { threshold: 1 }).observe(sentinel);
    }
})();
