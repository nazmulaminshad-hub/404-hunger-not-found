import calendar
from decimal import Decimal

from django import forms
from django.core.exceptions import ValidationError
from django.forms import inlineformset_factory

from .models import (
    Budget,
    BudgetExpense,
    FamilyFoodPreference,
    FamilyMember,
    GroceryItem,
    GroceryList,
    Ingredient,
    Leftover,
    MealPlan,
    PantryItem,
    PurchaseItem,
    Recipe,
    RecipeIngredient,
)


class ProfileForm(forms.Form):
    first_name = forms.CharField(
        label="First name",
        max_length=150,
        required=False,
        widget=forms.TextInput(
            attrs={"class": "form-control", "autocomplete": "given-name"}
        ),
    )
    last_name = forms.CharField(
        label="Last name",
        max_length=150,
        required=False,
        widget=forms.TextInput(
            attrs={"class": "form-control", "autocomplete": "family-name"}
        ),
    )
    email = forms.EmailField(
        required=False,
        widget=forms.EmailInput(
            attrs={"class": "form-control", "autocomplete": "email"}
        ),
    )
    address = forms.CharField(
        max_length=255,
        required=False,
        widget=forms.Textarea(
            attrs={"class": "form-control", "rows": 3, "autocomplete": "street-address"}
        ),
    )

    def __init__(self, *args, user, profile, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        self.profile = profile
        if not self.is_bound:
            self.initial.update(
                {
                    "first_name": user.first_name,
                    "last_name": user.last_name,
                    "email": user.email,
                    "address": profile.address,
                }
            )

    def save(self):
        self.user.first_name = self.cleaned_data["first_name"]
        self.user.last_name = self.cleaned_data["last_name"]
        self.user.email = self.cleaned_data["email"]
        self.user.save(update_fields=("first_name", "last_name", "email"))
        self.profile.address = self.cleaned_data["address"]
        self.profile.save(update_fields=("address",))


class FamilyMemberForm(forms.ModelForm):
    class Meta:
        model = FamilyMember
        fields = ("name", "age", "relationship")
        widgets = {
            "name": forms.TextInput(attrs={"class": "form-control"}),
            "age": forms.NumberInput(
                attrs={"class": "form-control", "min": 0, "step": 1}
            ),
            "relationship": forms.TextInput(attrs={"class": "form-control"}),
        }


class FamilyFoodPreferenceForm(forms.ModelForm):
    class Meta:
        model = FamilyFoodPreference
        fields = ("preference_type", "ingredient", "custom_text")
        widgets = {
            "preference_type": forms.Select(attrs={"class": "form-select"}),
            "ingredient": forms.Select(attrs={"class": "form-select"}),
            "custom_text": forms.TextInput(
                attrs={
                    "class": "form-control",
                    "placeholder": "Enter a food or preference not listed",
                }
            ),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["ingredient"].queryset = Ingredient.objects.order_by("name")
        self.fields["ingredient"].required = False
        self.fields["custom_text"].required = False

    def clean_custom_text(self):
        return self.cleaned_data.get("custom_text", "").strip()


class RecipeForm(forms.ModelForm):
    class Meta:
        model = Recipe
        fields = (
            "title",
            "description",
            "instructions",
            "preparation_time",
            "cooking_time",
            "servings",
            "image_url",
        )
        widgets = {
            "title": forms.TextInput(attrs={"class": "form-control"}),
            "description": forms.Textarea(attrs={"class": "form-control", "rows": 3}),
            "instructions": forms.Textarea(attrs={"class": "form-control", "rows": 6}),
            "preparation_time": forms.NumberInput(attrs={"class": "form-control", "min": 0}),
            "cooking_time": forms.NumberInput(attrs={"class": "form-control", "min": 0}),
            "servings": forms.NumberInput(attrs={"class": "form-control", "min": 1}),
            "image_url": forms.URLInput(attrs={"class": "form-control"}),
        }

    def clean_servings(self):
        servings = self.cleaned_data["servings"]
        if servings < 1:
            raise ValidationError("Servings must be at least one.")
        return servings


class RecipeIngredientForm(forms.ModelForm):
    class Meta:
        model = RecipeIngredient
        fields = ("ingredient", "quantity", "unit")
        widgets = {
            "ingredient": forms.Select(attrs={"class": "form-select"}),
            "quantity": forms.NumberInput(
                attrs={"class": "form-control", "min": "0.01", "step": "0.01"}
            ),
            "unit": forms.TextInput(attrs={"class": "form-control", "placeholder": "e.g. cups"}),
        }

    def clean_quantity(self):
        quantity = self.cleaned_data["quantity"]
        if quantity <= 0:
            raise ValidationError("Quantity must be greater than zero.")
        return quantity


RecipeIngredientFormSet = inlineformset_factory(
    Recipe,
    RecipeIngredient,
    form=RecipeIngredientForm,
    extra=1,
    can_delete=True,
)


class MealPlanForm(forms.ModelForm):
    def __init__(self, *args, user=None, **kwargs):
        self.user = user
        super().__init__(*args, **kwargs)
        self.fields["recipe"].queryset = Recipe.objects.order_by("title")

    class Meta:
        model = MealPlan
        fields = ("recipe", "date", "meal_type", "servings")
        widgets = {
            "recipe": forms.Select(attrs={"class": "form-select"}),
            "date": forms.DateInput(attrs={"class": "form-control", "type": "date"}),
            "meal_type": forms.Select(attrs={"class": "form-select"}),
            "servings": forms.NumberInput(attrs={"class": "form-control", "min": 1}),
        }

    def clean_servings(self):
        servings = self.cleaned_data["servings"]
        if servings < 1:
            raise ValidationError("Servings must be at least one.")
        return servings

    def clean(self):
        cleaned_data = super().clean()
        plan_date = cleaned_data.get("date")
        meal_type = cleaned_data.get("meal_type")

        if self.user and plan_date and meal_type:
            duplicate = MealPlan.objects.filter(
                user=self.user,
                date=plan_date,
                meal_type=meal_type,
            )
            if self.instance.pk:
                duplicate = duplicate.exclude(pk=self.instance.pk)
            if duplicate.exists():
                self.add_error(
                    "meal_type",
                    "You already have a planned meal for this date and meal type.",
                )

        return cleaned_data


class IngredientSelectionMixin:
    ingredient_help_text = (
        "Choose an existing ingredient or leave it empty to create one below."
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["ingredient"] = forms.ModelChoiceField(
            queryset=Ingredient.objects.none(),
            required=False,
            empty_label="Choose an existing ingredient",
            help_text=self.ingredient_help_text,
            widget=forms.Select(
                attrs={"class": "form-select", "data-existing-ingredient": "true"}
            ),
        )
        self.fields["new_ingredient_name"] = forms.CharField(
            max_length=100,
            required=False,
            label="New ingredient name",
            help_text="Enter a name to create or reuse a shared ingredient.",
            widget=forms.TextInput(
                attrs={
                    "class": "form-control",
                    "placeholder": "e.g. Rolled oats",
                    "data-new-ingredient-name": "true",
                }
            ),
        )
        self.fields["new_ingredient_category"] = forms.CharField(
            max_length=100,
            required=False,
            label="Category for new ingredient",
            widget=forms.TextInput(
                attrs={"class": "form-control", "placeholder": "e.g. Grains"}
            ),
        )
        self.fields["ingredient"].queryset = Ingredient.objects.order_by("name")
        if self.instance.pk:
            self.initial.setdefault("ingredient", self.instance.ingredient_id)
        self.order_fields(
            [
                "ingredient",
                "new_ingredient_name",
                "new_ingredient_category",
                "quantity",
                "unit",
                "estimated_unit_price",
                "expiry_date",
            ]
        )

    def clean_quantity(self):
        quantity = self.cleaned_data["quantity"]
        if quantity <= 0:
            raise ValidationError("Quantity must be greater than zero.")
        return quantity

    def clean(self):
        cleaned_data = super().clean()
        ingredient = cleaned_data.get("ingredient")
        new_name = cleaned_data.get("new_ingredient_name", "").strip()
        new_category = cleaned_data.get("new_ingredient_category", "").strip()

        if ingredient and new_name:
            self.add_error(
                "new_ingredient_name",
                "Choose an existing ingredient or enter a new one, not both.",
            )
        elif not ingredient and not new_name:
            self.add_error("ingredient", "Choose or create an ingredient.")
        elif new_name:
            existing_ingredient = Ingredient.objects.filter(name__iexact=new_name).first()
            if existing_ingredient:
                cleaned_data["ingredient"] = existing_ingredient
                cleaned_data["new_ingredient_name"] = ""
            else:
                cleaned_data["new_ingredient_name"] = new_name
                cleaned_data["new_ingredient_category"] = new_category

        return cleaned_data

    def save(self, commit=True):
        pantry_item = super().save(commit=False)
        ingredient = self.cleaned_data.get("ingredient")
        new_name = self.cleaned_data.get("new_ingredient_name")
        if new_name:
            ingredient, _ = Ingredient.objects.get_or_create(
                name=new_name,
                defaults={
                    "category": self.cleaned_data.get("new_ingredient_category", "")
                },
            )
        pantry_item.ingredient = ingredient
        if commit:
            pantry_item.save()
        return pantry_item


class PantryItemForm(IngredientSelectionMixin, forms.ModelForm):
    class Meta:
        model = PantryItem
        fields = ("quantity", "unit", "low_stock_threshold", "expiry_date")
        widgets = {
            "quantity": forms.NumberInput(
                attrs={"class": "form-control", "min": "0.01", "step": "0.01"}
            ),
            "unit": forms.TextInput(
                attrs={"class": "form-control", "placeholder": "e.g. kg, packs, pieces"}
            ),
            "low_stock_threshold": forms.NumberInput(
                attrs={"class": "form-control", "min": "0.01", "step": "0.01"}
            ),
            "expiry_date": forms.DateInput(
                attrs={"class": "form-control", "type": "date"}
            ),
        }

    def clean_low_stock_threshold(self):
        threshold = self.cleaned_data.get("low_stock_threshold")
        if threshold is not None and threshold <= 0:
            raise ValidationError("Low-stock threshold must be greater than zero.")
        return threshold


class GroceryListForm(forms.ModelForm):
    class Meta:
        model = GroceryList
        fields = ("title",)
        widgets = {
            "title": forms.TextInput(
                attrs={"class": "form-control", "placeholder": "e.g. Weekly groceries"}
            ),
        }


class GroceryItemForm(IngredientSelectionMixin, forms.ModelForm):
    ingredient_help_text = (
        "Choose an existing ingredient or leave it empty to create one below."
    )

    class Meta:
        model = GroceryItem
        fields = ("quantity", "unit", "estimated_unit_price")
        widgets = {
            "quantity": forms.NumberInput(
                attrs={"class": "form-control", "min": "0.01", "step": "0.01"}
            ),
            "unit": forms.TextInput(
                attrs={"class": "form-control", "placeholder": "e.g. kg, packs, pieces"}
            ),
            "estimated_unit_price": forms.NumberInput(
                attrs={"class": "form-control", "min": "0", "step": "0.01"}
            ),
        }


class GroceryPurchaseForm(forms.Form):
    is_purchased = forms.BooleanField(
        required=False,
        widget=forms.CheckboxInput(attrs={"class": "form-check-input"}),
    )


class PurchaseRecordForm(forms.Form):
    discount_amount = forms.DecimalField(
        required=False,
        initial=Decimal("0.00"),
        min_value=Decimal("0.00"),
        max_digits=18,
        decimal_places=2,
        widget=forms.NumberInput(
            attrs={"class": "form-control", "min": "0", "step": "0.01"}
        ),
    )
    payment_method = forms.CharField(
        max_length=50,
        widget=forms.TextInput(
            attrs={
                "class": "form-control",
                "placeholder": "e.g. Cash, card, or digital wallet",
            }
        ),
    )

    def __init__(self, *args, eligible_items, **kwargs):
        super().__init__(*args, **kwargs)
        self.eligible_items = list(eligible_items)
        self.purchase_item_rows = []
        for item in self.eligible_items:
            select_name = f"include_item_{item.pk}"
            price_name = f"actual_unit_price_{item.pk}"
            self.fields[select_name] = forms.BooleanField(
                required=False,
                label=item.ingredient.name,
                widget=forms.CheckboxInput(attrs={"class": "form-check-input"}),
            )
            self.fields[price_name] = forms.DecimalField(
                required=False,
                min_value=Decimal("0.00"),
                max_digits=10,
                decimal_places=2,
                label="Actual unit price",
                widget=forms.NumberInput(
                    attrs={
                        "class": "form-control",
                        "min": "0",
                        "step": "0.01",
                        "placeholder": "Enter actual price",
                    }
                ),
            )
            self.purchase_item_rows.append(
                {
                    "item": item,
                    "select": self[select_name],
                    "price": self[price_name],
                }
            )

    def clean(self):
        cleaned_data = super().clean()
        purchase_lines = []
        has_selected_item = False
        prices_valid = True

        for item in self.eligible_items:
            select_name = f"include_item_{item.pk}"
            price_name = f"actual_unit_price_{item.pk}"
            if not cleaned_data.get(select_name):
                continue

            has_selected_item = True
            actual_unit_price = cleaned_data.get(price_name)
            if actual_unit_price is None:
                prices_valid = False
                if not self.has_error(price_name):
                    self.add_error(price_name, "Enter the actual unit price.")
                continue

            line_total = PurchaseItem.calculate_line_total(
                item.quantity,
                actual_unit_price,
            )
            purchase_lines.append(
                {
                    "item": item,
                    "actual_unit_price": actual_unit_price,
                    "line_total": line_total,
                }
            )

        if not has_selected_item:
            self.add_error(None, "Select at least one purchased item.")
            prices_valid = False

        if not prices_valid or len(purchase_lines) != sum(
            bool(cleaned_data.get(f"include_item_{item.pk}"))
            for item in self.eligible_items
        ):
            return cleaned_data

        subtotal = sum(
            (line["line_total"] for line in purchase_lines),
            Decimal("0.00"),
        )
        discount_amount = cleaned_data.get("discount_amount") or Decimal("0.00")
        if discount_amount > subtotal:
            self.add_error(
                "discount_amount",
                "Discount cannot exceed the purchase subtotal.",
            )
            return cleaned_data

        cleaned_data["purchase_lines"] = purchase_lines
        cleaned_data["subtotal"] = subtotal
        cleaned_data["discount_amount"] = discount_amount
        cleaned_data["final_total"] = subtotal - discount_amount
        return cleaned_data


class BudgetForm(forms.ModelForm):
    def __init__(self, *args, user=None, **kwargs):
        self.user = user
        super().__init__(*args, **kwargs)

    class Meta:
        model = Budget
        fields = ("title", "month", "year", "total_amount")
        widgets = {
            "title": forms.TextInput(attrs={"class": "form-control"}),
            "month": forms.NumberInput(
                attrs={"class": "form-control", "min": 1, "max": 12}
            ),
            "year": forms.NumberInput(
                attrs={"class": "form-control", "min": 1}
            ),
            "total_amount": forms.NumberInput(
                attrs={"class": "form-control", "min": "0.01", "step": "0.01"}
            ),
        }

    def clean_month(self):
        month = self.cleaned_data["month"]
        if not 1 <= month <= 12:
            raise ValidationError("Month must be between 1 and 12.")
        return month

    def clean_year(self):
        year = self.cleaned_data["year"]
        if year < 1:
            raise ValidationError("Year must be greater than zero.")
        return year

    def clean_total_amount(self):
        amount = self.cleaned_data["total_amount"]
        if amount <= 0:
            raise ValidationError("Budget amount must be greater than zero.")
        return amount

    def clean(self):
        cleaned_data = super().clean()
        month = cleaned_data.get("month")
        year = cleaned_data.get("year")
        if self.user and month and year:
            duplicates = Budget.objects.filter(
                user=self.user,
                month=month,
                year=year,
            )
            if self.instance.pk:
                duplicates = duplicates.exclude(pk=self.instance.pk)
            if duplicates.exists():
                self.add_error(
                    "month",
                    "A budget already exists for this month and year.",
                )
        return cleaned_data


class BudgetPeriodForm(forms.Form):
    MONTH_CHOICES = tuple(
        (str(month), calendar.month_name[month])
        for month in range(1, 13)
    )

    month = forms.ChoiceField(
        choices=MONTH_CHOICES,
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    year = forms.IntegerField(
        min_value=1,
        widget=forms.NumberInput(
            attrs={"class": "form-control", "min": 1, "step": 1}
        ),
    )


class BudgetExpenseForm(forms.ModelForm):
    def __init__(self, *args, budget=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.budget = budget
        if self.budget is None and self.instance.pk:
            self.budget = self.instance.budget

    class Meta:
        model = BudgetExpense
        fields = ("description", "amount", "expense_date")
        widgets = {
            "description": forms.TextInput(attrs={"class": "form-control"}),
            "amount": forms.NumberInput(
                attrs={"class": "form-control", "min": "0.01", "step": "0.01"}
            ),
            "expense_date": forms.DateInput(
                attrs={"class": "form-control", "type": "date"}
            ),
        }

    def clean_amount(self):
        amount = self.cleaned_data["amount"]
        if amount <= 0:
            raise ValidationError("Expense amount must be greater than zero.")
        return amount

    def clean_expense_date(self):
        expense_date = self.cleaned_data["expense_date"]
        if self.budget and (
            expense_date.month != self.budget.month
            or expense_date.year != self.budget.year
        ):
            raise ValidationError(
                "Expense date must be within the budget month and year."
            )
        return expense_date


class ExpenseFilterForm(forms.Form):
    search = forms.CharField(
        required=False,
        max_length=200,
        label="Search description",
        widget=forms.SearchInput(
            attrs={"class": "form-control", "placeholder": "Search expenses"}
        ),
    )
    expense_date = forms.DateField(
        required=False,
        label="Filter by date",
        widget=forms.DateInput(
            attrs={"class": "form-control", "type": "date"}
        ),
    )


class ReportDateRangeForm(forms.Form):
    start_date = forms.DateField(
        label="Start date",
        widget=forms.DateInput(
            attrs={"class": "form-control", "type": "date"}
        ),
    )
    end_date = forms.DateField(
        label="End date",
        widget=forms.DateInput(
            attrs={"class": "form-control", "type": "date"}
        ),
    )

    def clean(self):
        cleaned_data = super().clean()
        start_date = cleaned_data.get("start_date")
        end_date = cleaned_data.get("end_date")
        if start_date and end_date and start_date > end_date:
            self.add_error("end_date", "End date cannot be before start date.")
        return cleaned_data


class LeftoverForm(forms.ModelForm):
    class Meta:
        model = Leftover
        fields = (
            "food_name",
            "recipe",
            "quantity",
            "unit",
            "stored_date",
            "use_by_date",
            "status",
            "notes",
        )
        widgets = {
            "food_name": forms.TextInput(
                attrs={"class": "form-control", "placeholder": "e.g. Vegetable soup"}
            ),
            "recipe": forms.Select(attrs={"class": "form-select"}),
            "quantity": forms.NumberInput(
                attrs={"class": "form-control", "min": "0.01", "step": "0.01"}
            ),
            "unit": forms.TextInput(
                attrs={"class": "form-control", "placeholder": "e.g. portions, cups"}
            ),
            "stored_date": forms.DateInput(
                attrs={"class": "form-control", "type": "date"}
            ),
            "use_by_date": forms.DateInput(
                attrs={"class": "form-control", "type": "date"}
            ),
            "status": forms.Select(attrs={"class": "form-select"}),
            "notes": forms.Textarea(
                attrs={"class": "form-control", "rows": 4}
            ),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["recipe"].queryset = Recipe.objects.order_by("title")
        self.fields["recipe"].required = False
        self.fields["use_by_date"].required = False

    def clean_quantity(self):
        quantity = self.cleaned_data["quantity"]
        if quantity <= 0:
            raise ValidationError("Quantity must be greater than zero.")
        return quantity

    def clean(self):
        cleaned_data = super().clean()
        stored_date = cleaned_data.get("stored_date")
        use_by_date = cleaned_data.get("use_by_date")
        if stored_date and use_by_date and use_by_date < stored_date:
            self.add_error(
                "use_by_date",
                "Use-by date cannot be earlier than the stored date.",
            )
        return cleaned_data


class LeftoverFilterForm(forms.Form):
    STATUS_CHOICES = (
        ("", "All"),
        ("available", "Available"),
        ("consumed", "Consumed"),
        ("discarded", "Discarded"),
        ("expired", "Expired"),
        ("expiring_soon", "Expiring Soon"),
    )

    search = forms.CharField(
        required=False,
        max_length=150,
        label="Search food name",
        widget=forms.SearchInput(
            attrs={"class": "form-control", "placeholder": "Search leftovers"}
        ),
    )
    status = forms.ChoiceField(
        required=False,
        choices=STATUS_CHOICES,
        widget=forms.Select(attrs={"class": "form-select"}),
    )
