document.addEventListener("DOMContentLoaded", function () {
    const ingredientSelect = document.querySelector("#id_ingredient");
    const newIngredientName = document.querySelector("#id_new_ingredient_name");
    const newIngredientCategory = document.querySelector("#id_new_ingredient_category");

    if (!ingredientSelect || !newIngredientName || !newIngredientCategory) {
        return;
    }

    newIngredientName.addEventListener("input", function () {
        if (newIngredientName.value.trim()) {
            ingredientSelect.value = "";
        }
    });

    ingredientSelect.addEventListener("change", function () {
        if (ingredientSelect.value) {
            newIngredientName.value = "";
            newIngredientCategory.value = "";
        }
    });
});
