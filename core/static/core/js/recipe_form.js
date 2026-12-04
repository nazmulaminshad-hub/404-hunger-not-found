document.addEventListener("DOMContentLoaded", function () {
    const form = document.querySelector(".recipe-editor");
    const container = form && form.querySelector("[data-formset-container]");
    const template = document.getElementById("empty-ingredient-form");
    const addButton = form && form.querySelector("[data-add-ingredient]");
    const totalForms = form && form.querySelector('input[name$="-TOTAL_FORMS"]');

    if (!form || !container || !template || !addButton || !totalForms) {
        return;
    }

    addButton.addEventListener("click", function () {
        const index = Number.parseInt(totalForms.value, 10);
        const row = template.innerHTML.replace(/__prefix__/g, index);
        container.insertAdjacentHTML("beforeend", row);
        totalForms.value = index + 1;
    });

    container.addEventListener("change", function (event) {
        if (event.target.matches('input[name$="-DELETE"]')) {
            event.target.closest(".recipe-ingredient-row").classList.toggle("is-marked-for-deletion", event.target.checked);
        }
    });
});
