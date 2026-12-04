
from django.contrib import admin
from .models import (
    UserProfile,
    FamilyMember,
    FamilyFoodPreference,
    Ingredient,
    Recipe,
    RecipeIngredient,
    MealPlan,
    Pantry,
    PantryItem,
    GroceryList,
    GroceryItem,
    ExpiryAlert,
    Budget,
    BudgetExpense,
)

admin.site.register(UserProfile)
admin.site.register(FamilyMember)
admin.site.register(FamilyFoodPreference)
admin.site.register(Ingredient)
admin.site.register(Recipe)
admin.site.register(RecipeIngredient)
admin.site.register(MealPlan)
admin.site.register(Pantry)
admin.site.register(PantryItem)
admin.site.register(GroceryList)
admin.site.register(GroceryItem)
admin.site.register(ExpiryAlert)
admin.site.register(Budget)
admin.site.register(BudgetExpense)
