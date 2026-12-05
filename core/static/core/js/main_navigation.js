(() => {
    const navigation = document.getElementById("main-navigation");
    const toggle = document.querySelector("[data-navigation-toggle]");

    if (!navigation || !toggle) {
        return;
    }

    const expandedStorageKey = "hunger-navigation-expanded";
    const storedExpanded = window.sessionStorage.getItem(expandedStorageKey);
    const isMobile = window.matchMedia("(max-width: 768px)").matches;
    const initialExpanded = storedExpanded === null
        ? !isMobile
        : storedExpanded === "true";

    const setExpanded = (expanded, remember = false) => {
        navigation.classList.toggle("is-collapsed", !expanded);
        document.body.classList.toggle("navigation-collapsed", !expanded);
        toggle.setAttribute("aria-expanded", String(expanded));

        if (remember) {
            window.sessionStorage.setItem(expandedStorageKey, String(expanded));
        }
    };

    setExpanded(initialExpanded);

    toggle.addEventListener("click", () => {
        const expanded = toggle.getAttribute("aria-expanded") !== "true";
        setExpanded(expanded, true);

        if (expanded) {
            const firstLink = navigation.querySelector("a[href]");
            if (firstLink) {
                firstLink.focus();
            }
        }
    });

    navigation.addEventListener("click", (event) => {
        const target = event.target;
        if (!(target instanceof Element)) {
            return;
        }

        if (target.closest("a")) {
            setExpanded(false, true);
        }
    });

    document.addEventListener("keydown", (event) => {
        if (
            event.key === "Escape"
            && toggle.getAttribute("aria-expanded") === "true"
        ) {
            setExpanded(false, true);
            toggle.focus();
        }
    });
})();
