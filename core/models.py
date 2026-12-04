
from django.db import models
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from decimal import Decimal, ROUND_HALF_UP
from django.utils import timezone


class UserProfile(models.Model):
    user = models.OneToOneField(
        User,
        on_delete=models.CASCADE,
        related_name="profile"
    )
    household_name = models.CharField(max_length=150, blank=True)
    phone_number = models.CharField(max_length=20, blank=True)
    address = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.user.username


class FamilyMember(models.Model):
    profile = models.ForeignKey(
        UserProfile,
        on_delete=models.CASCADE,
        related_name="family_members",
    )
    name = models.CharField(max_length=100)
    age = models.PositiveIntegerField()
    relationship = models.CharField(max_length=50)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name", "pk"]

    def __str__(self):
        return self.name


class FamilyFoodPreference(models.Model):
    PREFERENCE_TYPES = (
        ("dietary", "Dietary Preference"),
        ("allergy", "Allergy"),
        ("disliked_food", "Disliked Food"),
        ("restriction", "Food Restriction"),
    )

    family_member = models.ForeignKey(
        FamilyMember,
        on_delete=models.CASCADE,
        related_name="preferences",
    )
    preference_type = models.CharField(max_length=20, choices=PREFERENCE_TYPES)
    ingredient = models.ForeignKey(
        "Ingredient",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="family_food_preferences",
    )
    custom_text = models.CharField(max_length=150, blank=True)

    class Meta:
        ordering = ["preference_type", "pk"]
        constraints = [
            models.CheckConstraint(
                condition=(
                    (
                        models.Q(ingredient__isnull=False)
                        & models.Q(custom_text="")
                    )
                    | (
                        models.Q(ingredient__isnull=True)
                        & ~models.Q(custom_text="")
                    )
                ),
                name="family_preference_item_or_text",
            )
        ]

    def clean(self):
        super().clean()
        has_ingredient = self.ingredient_id is not None
        has_custom_text = bool(self.custom_text.strip())
        if has_ingredient and has_custom_text:
            raise ValidationError(
                {"custom_text": "Choose an ingredient or enter custom text, not both."}
            )
        if not has_ingredient and not has_custom_text:
            raise ValidationError(
                {"custom_text": "Choose an ingredient or enter a custom food or preference."}
            )

    @property
    def item_name(self):
        return self.ingredient.name if self.ingredient_id else self.custom_text

    def __str__(self):
        return f"{self.get_preference_type_display()}: {self.item_name}"


class Ingredient(models.Model):
    name = models.CharField(max_length=100, unique=True)
    category = models.CharField(max_length=100, blank=True)

    def __str__(self):
        return self.name


class Recipe(models.Model):
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    instructions = models.TextField()
    preparation_time = models.PositiveIntegerField(default=0)
    cooking_time = models.PositiveIntegerField(default=0)
    servings = models.PositiveIntegerField(default=1)
    image_url = models.URLField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.title


class RecipeIngredient(models.Model):
    recipe = models.ForeignKey(
        Recipe,
        on_delete=models.CASCADE,
        related_name="recipe_ingredients"
    )
    ingredient = models.ForeignKey(
        Ingredient,
        on_delete=models.CASCADE
    )
    quantity = models.DecimalField(max_digits=8, decimal_places=2)
    unit = models.CharField(max_length=30)

    class Meta:
        unique_together = ("recipe", "ingredient")

    def __str__(self):
        return f"{self.ingredient.name} - {self.quantity} {self.unit}"

class MealPlan(models.Model):

    MEAL_TYPES = [
        ("breakfast", "Breakfast"),
        ("lunch", "Lunch"),
        ("dinner", "Dinner"),
        ("snack", "Snack"),
    ]

    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="meal_plans"
    )

    recipe = models.ForeignKey(
        Recipe,
        on_delete=models.CASCADE,
        related_name="planned_meals"
    )

    date = models.DateField()

    meal_type = models.CharField(
        max_length=20,
        choices=MEAL_TYPES
    )

    servings = models.PositiveIntegerField(default=1)

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["date", "meal_type"]
        unique_together = ("user", "date", "meal_type")

    def __str__(self):
        return f"{self.user.username} - {self.meal_type} - {self.date}"

class Pantry(models.Model):
    user = models.OneToOneField(
        User,
        on_delete=models.CASCADE,
        related_name="pantry"
    )
    name = models.CharField(max_length=150, default="My Pantry")
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.user.username}'s Pantry"


class PantryItem(models.Model):
    pantry = models.ForeignKey(
        Pantry,
        on_delete=models.CASCADE,
        related_name="items"
    )
    ingredient = models.ForeignKey(
        Ingredient,
        on_delete=models.CASCADE
    )
    quantity = models.DecimalField(max_digits=8, decimal_places=2)
    unit = models.CharField(max_length=30)
    low_stock_threshold = models.DecimalField(
        max_digits=8,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal("0.01"))],
        help_text="Optional low-stock threshold, using the same unit as the quantity.",
    )
    expiry_date = models.DateField(null=True, blank=True)
    added_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(low_stock_threshold__isnull=True)
                    | models.Q(low_stock_threshold__gt=0)
                ),
                name="pantry_item_threshold_positive",
            ),
        ]

    def __str__(self):
        return f"{self.ingredient.name} - {self.quantity} {self.unit}"

class GroceryList(models.Model):
    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="grocery_lists"
    )
    title = models.CharField(max_length=150, default="My Grocery List")
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.user.username} - {self.title}"


class GroceryItem(models.Model):
    grocery_list = models.ForeignKey(
        GroceryList,
        on_delete=models.CASCADE,
        related_name="items"
    )
    ingredient = models.ForeignKey(
        Ingredient,
        on_delete=models.CASCADE
    )
    quantity = models.DecimalField(max_digits=8, decimal_places=2)
    unit = models.CharField(max_length=30)
    estimated_unit_price = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal("0.00"))],
        help_text="Optional estimated price per unit. Leave blank if unknown.",
    )
    is_purchased = models.BooleanField(default=False)
    added_at = models.DateTimeField(auto_now_add=True)

    @property
    def estimated_total(self):
        if self.estimated_unit_price is None:
            return None
        return self.quantity * self.estimated_unit_price

    def __str__(self):
        return self.ingredient.name

class ExpiryAlert(models.Model):
    pantry_item = models.OneToOneField(
        PantryItem,
        on_delete=models.CASCADE,
        related_name="expiry_alert"
    )
    alert_date = models.DateField()
    is_sent = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Expiry Alert: {self.pantry_item.ingredient.name}"

class Budget(models.Model):
    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="budgets"
    )
    title = models.CharField(max_length=150, default="Monthly Food Budget")
    month = models.PositiveIntegerField()
    year = models.PositiveIntegerField()
    total_amount = models.DecimalField(max_digits=10, decimal_places=2)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ("user", "month", "year")
        ordering = ["-year", "-month"]

    def __str__(self):
        return f"{self.user.username} - {self.month}/{self.year}"


class BudgetExpense(models.Model):
    budget = models.ForeignKey(
        Budget,
        on_delete=models.CASCADE,
        related_name="expenses"
    )
    description = models.CharField(max_length=200)
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    expense_date = models.DateField()
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.description} - {self.amount}"


class Purchase(models.Model):
    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="purchases",
    )
    purchase_date = models.DateTimeField(default=timezone.now)
    subtotal = models.DecimalField(max_digits=18, decimal_places=2)
    discount_amount = models.DecimalField(
        max_digits=18,
        decimal_places=2,
        default=Decimal("0.00"),
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    final_total = models.DecimalField(max_digits=18, decimal_places=2)
    payment_method = models.CharField(max_length=50)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-purchase_date", "-pk"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(subtotal__gte=0),
                name="purch_subtotal_nonneg",
            ),
            models.CheckConstraint(
                condition=models.Q(discount_amount__gte=0),
                name="purch_discount_nonneg",
            ),
            models.CheckConstraint(
                condition=models.Q(discount_amount__lte=models.F("subtotal")),
                name="purch_discount_lte_subtotal",
            ),
            models.CheckConstraint(
                condition=models.Q(final_total__gte=0),
                name="purch_final_nonneg",
            ),
        ]

    def clean(self):
        if self.subtotal is None or self.discount_amount is None:
            return
        if self.discount_amount > self.subtotal:
            raise ValidationError(
                {"discount_amount": "Discount cannot exceed the purchase subtotal."}
            )
        if self.final_total is not None and self.final_total != (
            self.subtotal - self.discount_amount
        ):
            raise ValidationError(
                {"final_total": "Final total must equal subtotal minus discount."}
            )

    def __str__(self):
        return f"Purchase {self.pk} by {self.user.username}"


class PurchaseItem(models.Model):
    purchase = models.ForeignKey(
        Purchase,
        on_delete=models.CASCADE,
        related_name="items",
    )
    item_name = models.CharField(max_length=200)
    quantity = models.DecimalField(
        max_digits=8,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.01"))],
    )
    unit = models.CharField(max_length=30)
    actual_unit_price = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    line_total = models.DecimalField(
        max_digits=18,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    source_grocery_item = models.ForeignKey(
        GroceryItem,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="purchase_records",
    )

    class Meta:
        ordering = ["pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["source_grocery_item"],
                name="purch_item_source_unique",
            ),
            models.CheckConstraint(
                condition=models.Q(quantity__gt=0),
                name="purch_item_qty_positive",
            ),
            models.CheckConstraint(
                condition=models.Q(actual_unit_price__gte=0),
                name="purch_item_price_nonneg",
            ),
            models.CheckConstraint(
                condition=models.Q(line_total__gte=0),
                name="purch_item_total_nonneg",
            ),
        ]

    @staticmethod
    def calculate_line_total(quantity, actual_unit_price):
        return (quantity * actual_unit_price).quantize(
            Decimal("0.01"),
            rounding=ROUND_HALF_UP,
        )

    def clean(self):
        if self.source_grocery_item_id and self.purchase_id:
            if self.source_grocery_item.grocery_list.user_id != self.purchase.user_id:
                raise ValidationError(
                    "Purchase item and source grocery item must have the same owner."
                )
        if self.quantity is None or self.actual_unit_price is None:
            return
        expected_total = self.calculate_line_total(
            self.quantity,
            self.actual_unit_price,
        )
        if self.line_total is not None and self.line_total != expected_total:
            raise ValidationError(
                {"line_total": "Line total must match quantity multiplied by unit price."}
            )

    def __str__(self):
        return f"{self.item_name} - {self.quantity} {self.unit}"


class Leftover(models.Model):

    STATUS_CHOICES = [
        ("available", "Available"),
        ("consumed", "Consumed"),
        ("discarded", "Discarded"),
    ]

    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="leftovers"
    )

    recipe = models.ForeignKey(
        Recipe,
        on_delete=models.SET_NULL,
        null=True,
        blank=True
    )

    food_name = models.CharField(max_length=150)
    quantity = models.DecimalField(max_digits=8, decimal_places=2)
    unit = models.CharField(max_length=30)

    stored_date = models.DateField()
    use_by_date = models.DateField(null=True, blank=True)

    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default="available"
    )

    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.food_name} - {self.status}"
