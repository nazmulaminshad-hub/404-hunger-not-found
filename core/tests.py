from datetime import timedelta
from decimal import Decimal
import re
from unittest.mock import patch

from django.contrib.auth.models import User
from django.db.models.deletion import ProtectedError
from django.test import Client, TestCase
from django.urls import resolve, reverse
from django.utils import timezone

from .forms import (
    BudgetExpenseForm,
    BudgetForm,
    FamilyFoodPreferenceForm,
    FamilyMemberForm,
    LeftoverForm,
    RecipeForm,
    RecipeIngredientForm,
)
from .models import (
    Leftover,
    Budget,
    BudgetExpense,
    FamilyFoodPreference,
    FamilyMember,
    GroceryItem,
    GroceryList,
    Ingredient,
    ExpiryAlert,
    MealPlan,
    Pantry,
    PantryItem,
    Purchase,
    PurchaseItem,
    Recipe,
    RecipeIngredient,
    UserProfile,
)
from . import views


class DashboardSummaryTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="dashboard_owner",
            password="safe-password",
        )
        self.other_user = User.objects.create_user(
            username="dashboard_other",
            password="safe-password",
        )
        self.today = timezone.localdate()
        self.week_start = self.today - timedelta(days=self.today.weekday())
        self.recipe = Recipe.objects.create(
            title="Dashboard vegetable bowl",
            instructions="Roast and serve.",
        )
        self.ingredient = Ingredient.objects.create(name="Dashboard tomato")

    def create_meal(self, *, user, date, meal_type, recipe=None):
        return MealPlan.objects.create(
            user=user,
            recipe=recipe or self.recipe,
            date=date,
            meal_type=meal_type,
            servings=2,
        )

    def test_dashboard_shows_only_current_users_meals_scheduled_today(self):
        self.create_meal(
            user=self.user,
            date=self.today,
            meal_type="breakfast",
        )
        other_recipe = Recipe.objects.create(
            title="Private other-user recipe",
            instructions="Keep private.",
        )
        self.create_meal(
            user=self.other_user,
            date=self.today,
            meal_type="dinner",
            recipe=other_recipe,
        )
        self.client.force_login(self.user)

        response = self.client.get(reverse("dashboard"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.context["today_meals"]), 1)
        self.assertEqual(
            response.context["today_meals"][0].get_meal_type_display(),
            "Breakfast",
        )
        self.assertContains(response, "Dashboard vegetable bowl")
        self.assertContains(response, "Breakfast")
        self.assertNotContains(response, "Private other-user recipe")

    def test_weekly_overview_covers_monday_to_sunday_and_empty_days(self):
        monday = self.week_start
        wednesday = monday + timedelta(days=2)
        self.create_meal(user=self.user, date=monday, meal_type="dinner")
        self.create_meal(user=self.user, date=monday, meal_type="breakfast")
        other_recipe = Recipe.objects.create(
            title="Other user's weekly recipe",
            instructions="Keep private.",
        )
        self.create_meal(
            user=self.other_user,
            date=wednesday,
            meal_type="lunch",
            recipe=other_recipe,
        )
        self.client.force_login(self.user)

        response = self.client.get(reverse("dashboard"))
        days = response.context["weekly_meal_overview"]

        self.assertEqual(len(days), 7)
        self.assertEqual(days[0]["date"], monday)
        self.assertEqual(days[-1]["date"], monday + timedelta(days=6))
        self.assertEqual(
            [meal.meal_type for meal in days[0]["meals"]],
            ["breakfast", "dinner"],
        )
        self.assertEqual(days[2]["meals"], [])
        self.assertContains(response, "Monday")
        self.assertContains(response, "Sunday")
        self.assertContains(response, "No meals planned for this day.")
        self.assertNotContains(response, "Other user's weekly recipe")

    def test_dashboard_shows_empty_states_when_no_meals_are_scheduled(self):
        self.client.force_login(self.user)

        response = self.client.get(reverse("dashboard"))

        self.assertEqual(response.context["today_meals"], [])
        self.assertTrue(
            all(not day["meals"] for day in response.context["weekly_meal_overview"])
        )
        self.assertContains(response, "No meals scheduled for today.")
        self.assertContains(response, "No meals planned for this day.")

    def test_grocery_summary_counts_match_grocery_dashboard_and_are_user_scoped(self):
        grocery_list = GroceryList.objects.create(user=self.user, title="My list")
        GroceryItem.objects.create(
            grocery_list=grocery_list,
            ingredient=self.ingredient,
            quantity="2.00",
            unit="kg",
            is_purchased=True,
        )
        GroceryItem.objects.create(
            grocery_list=grocery_list,
            ingredient=self.ingredient,
            quantity="1.00",
            unit="kg",
            is_purchased=True,
        )
        GroceryItem.objects.create(
            grocery_list=grocery_list,
            ingredient=self.ingredient,
            quantity="3.00",
            unit="kg",
            is_purchased=False,
        )
        other_list = GroceryList.objects.create(
            user=self.other_user,
            title="Other user's list",
        )
        GroceryItem.objects.create(
            grocery_list=other_list,
            ingredient=self.ingredient,
            quantity="5.00",
            unit="kg",
            is_purchased=True,
        )
        self.client.force_login(self.user)

        dashboard_response = self.client.get(reverse("dashboard"))
        grocery_response = self.client.get(reverse("grocery_dashboard"))

        self.assertEqual(dashboard_response.context["total_grocery_items"], 3)
        self.assertEqual(dashboard_response.context["purchased_grocery_items"], 2)
        self.assertEqual(dashboard_response.context["pending_grocery_items"], 1)
        self.assertContains(dashboard_response, "Grocery Summary")
        self.assertContains(dashboard_response, "Total Grocery Items")
        self.assertContains(dashboard_response, "Purchased Items")
        self.assertContains(dashboard_response, "Pending Items")
        self.assertContains(
            dashboard_response,
            '<div class="dashboard-grocery-metric">',
            count=3,
        )
        self.assertEqual(
            dashboard_response.context["total_grocery_items"],
            grocery_response.context["total_items"],
        )
        self.assertEqual(
            dashboard_response.context["purchased_grocery_items"],
            grocery_response.context["purchased_count"],
        )
        self.assertEqual(
            dashboard_response.context["pending_grocery_items"],
            grocery_response.context["pending_count"],
        )

    def test_anonymous_root_redirects_to_login_without_exposing_user_data(self):
        self.create_meal(
            user=self.user,
            date=self.today,
            meal_type="breakfast",
        )
        grocery_list = GroceryList.objects.create(user=self.user, title="Private list")
        GroceryItem.objects.create(
            grocery_list=grocery_list,
            ingredient=self.ingredient,
            quantity="1.00",
            unit="kg",
            is_purchased=True,
        )

        response = self.client.get(reverse("home"))

        self.assertRedirects(response, reverse("login"))
        self.assertNotContains(
            response,
            "Dashboard vegetable bowl",
            status_code=302,
        )

    def test_authenticated_root_redirects_to_dashboard(self):
        self.client.force_login(self.user)

        response = self.client.get(reverse("home"))

        self.assertRedirects(response, reverse("dashboard"))

    def test_dashboard_direct_access_requires_authentication(self):
        response = self.client.get(reverse("dashboard"))

        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.url.startswith(reverse("login")))
        self.assertIn("dashboard", response.url)


class MainNavigationTests(TestCase):
    navigation_routes = (
        "dashboard",
        "meal_plan_week",
        "recipe_list",
        "pantry_dashboard",
        "grocery_dashboard",
        "purchase_history",
        "expiry_alert_list",
        "leftover_dashboard",
        "budget_dashboard",
        "reports_dashboard",
        "family_dashboard",
        "profile",
    )

    def setUp(self):
        self.user = User.objects.create_user(
            username="navigation-user",
            password="safe-password",
        )
        self.client.force_login(self.user)

    def assert_navigation_present(self, response):
        for route_name in self.navigation_routes:
            url = reverse(route_name)
            self.assertContains(response, f'href="{url}"')
            self.assertEqual(resolve(url).url_name, route_name)

        self.assertContains(response, 'aria-controls="main-navigation"')
        self.assertContains(response, 'aria-label="Toggle main navigation"')
        self.assertNotContains(response, "Admin Panel")
        self.assertNotContains(response, 'href="/admin/"')

    def test_dashboard_navigation_has_all_user_facing_routes(self):
        response = self.client.get(reverse("dashboard"))

        self.assertEqual(response.status_code, 200)
        self.assert_navigation_present(response)
        self.assertContains(
            response,
            f'<a class="active" href="{reverse("dashboard")}">My Kitchen</a>',
        )
        self.assertContains(response, "<h2>My Kitchen</h2>")
        self.assertContains(response, "<title>My Kitchen | 404 Hunger Not Found</title>")

    def test_shared_navigation_preserves_logout_and_active_recipe_link(self):
        response = self.client.get(reverse("recipe_list"))

        self.assertEqual(response.status_code, 200)
        self.assert_navigation_present(response)
        self.assertContains(
            response,
            f'href="{reverse("dashboard")}">My Kitchen</a>',
        )
        self.assertContains(response, f'action="{reverse("logout")}"')
        self.assertContains(
            response,
            f'<a class="active" href="{reverse("recipe_list")}">Recipes</a>',
        )


class RecipeManagementTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_superuser(
            username="mealplanner",
            password="safe-password",
        )
        self.ingredient = Ingredient.objects.create(name="Tomato")
        self.recipe = Recipe.objects.create(
            title="Tomato soup",
            description="A simple soup.",
            instructions="Simmer the tomatoes.",
            preparation_time=10,
            cooking_time=25,
            servings=2,
        )

    def test_recipe_list_can_be_searched_by_title(self):
        Recipe.objects.create(title="Green salad", instructions="Toss together.")

        response = self.client.get(reverse("recipe_list"), {"q": "tomato"})

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Tomato soup")
        self.assertNotContains(response, "Green salad")

    def test_recipe_detail_shows_ingredient_quantities(self):
        RecipeIngredient.objects.create(
            recipe=self.recipe,
            ingredient=self.ingredient,
            quantity="2.00",
            unit="cups",
        )

        response = self.client.get(reverse("recipe_detail", args=[self.recipe.pk]))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "10 min")
        self.assertContains(response, "25 min")
        self.assertContains(response, "2 cups")

    def test_recipe_changes_require_authentication(self):
        response = self.client.get(reverse("recipe_create"))

        self.assertRedirects(
            response,
            f"{reverse('login')}?next={reverse('recipe_create')}",
        )

    def test_users_without_recipe_permissions_cannot_mutate_shared_catalog(self):
        non_staff_user = User.objects.create_user(
            username="recipe-reader",
            password="safe-password",
        )
        self.client.force_login(non_staff_user)

        self.assertEqual(self.client.get(reverse("recipe_create")).status_code, 403)
        self.assertEqual(
            self.client.post(reverse("recipe_create"), {}).status_code,
            403,
        )
        self.assertEqual(
            self.client.get(reverse("recipe_edit", args=[self.recipe.pk])).status_code,
            403,
        )
        self.assertEqual(
            self.client.post(
                reverse("recipe_edit", args=[self.recipe.pk]),
                {},
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.get(reverse("recipe_delete", args=[self.recipe.pk])).status_code,
            403,
        )
        self.assertEqual(
            self.client.post(reverse("recipe_delete", args=[self.recipe.pk])).status_code,
            403,
        )
        self.assertNotContains(
            self.client.get(reverse("recipe_list")),
            "+ Add recipe",
        )
        detail_response = self.client.get(
            reverse("recipe_detail", args=[self.recipe.pk])
        )
        self.assertEqual(detail_response.status_code, 200)
        self.assertNotContains(detail_response, "Edit recipe")
        self.assertTrue(Recipe.objects.filter(pk=self.recipe.pk).exists())

    def test_staff_without_recipe_permissions_cannot_mutate_shared_catalog(self):
        staff_user = User.objects.create_user(
            username="staff-without-recipe-permissions",
            password="safe-password",
            is_staff=True,
        )
        self.client.force_login(staff_user)

        self.assertEqual(self.client.get(reverse("recipe_create")).status_code, 403)
        self.assertEqual(
            self.client.get(reverse("recipe_edit", args=[self.recipe.pk])).status_code,
            403,
        )
        self.assertEqual(
            self.client.post(reverse("recipe_delete", args=[self.recipe.pk])).status_code,
            403,
        )
        self.assertTrue(Recipe.objects.filter(pk=self.recipe.pk).exists())

    def test_recipe_form_rejects_zero_servings_and_ingredient_quantity(self):
        recipe_form = RecipeForm(
            data={
                "title": "Tomato soup",
                "instructions": "Simmer the tomatoes.",
                "preparation_time": 10,
                "cooking_time": 25,
                "servings": 0,
            }
        )
        ingredient_form = RecipeIngredientForm(
            data={
                "ingredient": self.ingredient.pk,
                "quantity": "0",
                "unit": "cups",
            }
        )

        self.assertFalse(recipe_form.is_valid())
        self.assertIn("servings", recipe_form.errors)
        self.assertFalse(ingredient_form.is_valid())
        self.assertIn("quantity", ingredient_form.errors)

    def test_create_and_edit_recipe_with_ingredients(self):
        self.client.force_login(self.user)
        create_data = {
            "title": "Herby tomato bowl",
            "description": "A quick lunch.",
            "instructions": "Chop and combine.",
            "preparation_time": 8,
            "cooking_time": 0,
            "servings": 3,
            "image_url": "",
            "ingredients-TOTAL_FORMS": 1,
            "ingredients-INITIAL_FORMS": 0,
            "ingredients-MIN_NUM_FORMS": 0,
            "ingredients-MAX_NUM_FORMS": 1000,
            "ingredients-0-ingredient": self.ingredient.pk,
            "ingredients-0-quantity": "1.50",
            "ingredients-0-unit": "cups",
            "ingredients-0-DELETE": "",
        }

        response = self.client.post(reverse("recipe_create"), create_data)

        self.assertEqual(response.status_code, 302)
        recipe = Recipe.objects.get(title="Herby tomato bowl")
        recipe_ingredient = RecipeIngredient.objects.get(recipe=recipe)
        self.assertEqual(recipe_ingredient.ingredient, self.ingredient)
        self.assertEqual(str(recipe_ingredient.quantity), "1.50")

        edit_data = {
            "title": "Herby tomato bowl",
            "description": "Updated lunch.",
            "instructions": "Chop, season, and combine.",
            "preparation_time": 9,
            "cooking_time": 0,
            "servings": 4,
            "image_url": "",
            "ingredients-TOTAL_FORMS": 2,
            "ingredients-INITIAL_FORMS": 1,
            "ingredients-MIN_NUM_FORMS": 0,
            "ingredients-MAX_NUM_FORMS": 1000,
            "ingredients-0-id": recipe_ingredient.pk,
            "ingredients-0-ingredient": self.ingredient.pk,
            "ingredients-0-quantity": "2.00",
            "ingredients-0-unit": "cups",
            "ingredients-0-DELETE": "",
            "ingredients-1-id": "",
            "ingredients-1-ingredient": "",
            "ingredients-1-quantity": "",
            "ingredients-1-unit": "",
            "ingredients-1-DELETE": "",
        }

        response = self.client.post(reverse("recipe_edit", args=[recipe.pk]), edit_data)

        self.assertRedirects(response, reverse("recipe_detail", args=[recipe.pk]))
        recipe.refresh_from_db()
        recipe_ingredient.refresh_from_db()
        self.assertEqual(recipe.preparation_time, 9)
        self.assertEqual(recipe.servings, 4)
        self.assertEqual(str(recipe_ingredient.quantity), "2.00")

    def test_delete_requires_confirmation_and_post(self):
        self.client.force_login(self.user)

        response = self.client.get(reverse("recipe_delete", args=[self.recipe.pk]))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "cannot be undone")

        response = self.client.post(reverse("recipe_delete", args=[self.recipe.pk]))

        self.assertRedirects(response, reverse("recipe_list"))
        self.assertFalse(Recipe.objects.filter(pk=self.recipe.pk).exists())


class AuthenticationSecurityTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="auth-user",
            password="Strong-Password-987!",
        )

    def test_login_page_links_to_registration(self):
        response = self.client.get(reverse("login"))

        self.assertContains(response, f'href="{reverse("register")}"')

    def test_login_rejects_invalid_credentials_and_creates_session_on_success(self):
        failed_response = self.client.post(
            reverse("login"),
            {"username": self.user.username, "password": "incorrect"},
        )
        self.assertEqual(failed_response.status_code, 200)
        self.assertNotIn("_auth_user_id", self.client.session)

        response = self.client.post(
            reverse("login"),
            {"username": self.user.username, "password": "Strong-Password-987!"},
        )
        self.assertRedirects(response, reverse("dashboard"))
        self.assertEqual(self.client.session.get("_auth_user_id"), str(self.user.pk))

    def test_registration_rejects_duplicate_usernames_and_weak_passwords(self):
        duplicate_response = self.client.post(
            reverse("register"),
            {
                "username": self.user.username,
                "password1": "Strong-Password-987!",
                "password2": "Strong-Password-987!",
            },
        )
        self.assertEqual(duplicate_response.status_code, 200)
        self.assertIn("username", duplicate_response.context["form"].errors)

        weak_response = self.client.post(
            reverse("register"),
            {
                "username": "weak-password-user",
                "password1": "password",
                "password2": "password",
            },
        )
        self.assertEqual(weak_response.status_code, 200)
        self.assertIn("password2", weak_response.context["form"].errors)
        self.assertFalse(User.objects.filter(username="weak-password-user").exists())

    def test_logout_requires_post_and_terminates_session(self):
        self.client.force_login(self.user)

        get_response = self.client.get(reverse("logout"))
        self.assertEqual(get_response.status_code, 405)
        self.assertEqual(self.client.session.get("_auth_user_id"), str(self.user.pk))

        post_response = self.client.post(reverse("logout"))
        self.assertRedirects(post_response, reverse("login"))
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_logout_requires_csrf_token(self):
        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(self.user)
        csrf_client.get(reverse("login"))

        rejected_response = csrf_client.post(reverse("logout"))
        self.assertEqual(rejected_response.status_code, 403)
        self.assertEqual(
            csrf_client.session.get("_auth_user_id"),
            str(self.user.pk),
        )

        csrf_token = csrf_client.cookies["csrftoken"].value
        accepted_response = csrf_client.post(
            reverse("logout"),
            HTTP_X_CSRFTOKEN=csrf_token,
        )
        self.assertRedirects(accepted_response, reverse("login"))
        self.assertNotIn("_auth_user_id", csrf_client.session)

    def test_admin_requires_staff_access(self):
        anonymous_response = self.client.get("/admin/")
        self.assertEqual(anonymous_response.status_code, 302)

        self.client.force_login(self.user)
        non_staff_response = self.client.get("/admin/")
        self.assertEqual(non_staff_response.status_code, 302)
        self.assertIn("/admin/login/", non_staff_response.url)

        staff_user = User.objects.create_user(
            username="admin-staff",
            password="safe-password",
            is_staff=True,
        )
        self.client.force_login(staff_user)
        staff_response = self.client.get("/admin/")
        self.assertEqual(staff_response.status_code, 200)


class ProfileManagementTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="profile-owner",
            password="safe-password",
            first_name="Ada",
            last_name="Lovelace",
            email="ada@example.com",
        )
        self.profile = UserProfile.objects.create(
            user=self.user,
            address="12 Analytical Engine Way",
        )
        self.other_user = User.objects.create_user(
            username="other-profile-owner",
            password="safe-password",
            first_name="Other",
            last_name="Person",
            email="other@example.com",
        )
        self.other_profile = UserProfile.objects.create(
            user=self.other_user,
            address="99 Other Street",
        )

    def profile_data(self, **overrides):
        data = {
            "first_name": "Ada",
            "last_name": "Lovelace",
            "email": "ada@example.com",
            "address": "12 Analytical Engine Way",
        }
        data.update(overrides)
        return data

    def test_profile_page_requires_login_and_displays_only_own_fields(self):
        anonymous_response = self.client.get(reverse("profile"))
        self.assertEqual(anonymous_response.status_code, 302)
        self.assertTrue(anonymous_response.url.startswith(reverse("login")))

        self.client.force_login(self.user)
        response = self.client.get(reverse("profile"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'name="csrfmiddlewaretoken"')
        self.assertContains(response, "Ada")
        self.assertContains(response, "Lovelace")
        self.assertContains(response, "ada@example.com")
        self.assertContains(response, "12 Analytical Engine Way")
        self.assertNotContains(response, "99 Other Street")
        self.assertContains(response, f'href="{reverse("profile")}"')

    def test_profile_navigation_is_available_from_dashboard(self):
        self.client.force_login(self.user)

        response = self.client.get(reverse("dashboard"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, f'href="{reverse("profile")}"')
        self.assertContains(response, ">Profile</a>")

    def test_profile_updates_name_email_and_address(self):
        self.client.force_login(self.user)

        response = self.client.post(
            reverse("profile"),
            self.profile_data(
                first_name="Grace",
                last_name="Hopper",
                email="grace@example.com",
                address="1 Compiler Lane",
            ),
        )

        self.assertRedirects(response, reverse("profile"))
        self.user.refresh_from_db()
        self.profile.refresh_from_db()
        self.assertEqual(self.user.first_name, "Grace")
        self.assertEqual(self.user.last_name, "Hopper")
        self.assertEqual(self.user.email, "grace@example.com")
        self.assertEqual(self.profile.address, "1 Compiler Lane")

    def test_profile_cannot_be_accessed_or_modified_by_submitted_user_ids(self):
        self.client.force_login(self.user)
        response = self.client.get(
            f"{reverse('profile')}{self.other_profile.pk}/"
        )
        self.assertEqual(response.status_code, 404)

        response = self.client.post(
            reverse("profile"),
            self.profile_data(
                first_name="Own",
                last_name="Updated",
                email="own@example.com",
                address="Own address",
                user=self.other_user.pk,
                profile=self.other_profile.pk,
            ),
        )

        self.assertRedirects(response, reverse("profile"))
        self.user.refresh_from_db()
        self.profile.refresh_from_db()
        self.other_user.refresh_from_db()
        self.other_profile.refresh_from_db()
        self.assertEqual(self.user.first_name, "Own")
        self.assertEqual(self.profile.address, "Own address")
        self.assertEqual(self.other_user.first_name, "Other")
        self.assertEqual(self.other_user.email, "other@example.com")
        self.assertEqual(self.other_profile.address, "99 Other Street")

    def test_invalid_email_is_rejected_without_saving_profile(self):
        self.client.force_login(self.user)

        response = self.client.post(
            reverse("profile"),
            self.profile_data(email="not-an-email"),
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn("email", response.context["form"].errors)
        self.user.refresh_from_db()
        self.profile.refresh_from_db()
        self.assertEqual(self.user.email, "ada@example.com")
        self.assertEqual(self.profile.address, "12 Analytical Engine Way")

    def test_profile_post_requires_csrf_token(self):
        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(self.user)
        csrf_client.get(reverse("profile"))

        response = csrf_client.post(
            reverse("profile"),
            self.profile_data(address="A forged update"),
        )

        self.assertEqual(response.status_code, 403)
        self.profile.refresh_from_db()
        self.assertEqual(self.profile.address, "12 Analytical Engine Way")


class MealPlanningTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="planner_one", password="safe-password")
        self.other_user = User.objects.create_user(username="planner_two", password="safe-password")
        self.recipe = Recipe.objects.create(
            title="Roasted vegetable bowl",
            instructions="Roast the vegetables and serve.",
        )
        self.plan_date = "2026-12-07"

    def meal_data(self, **overrides):
        data = {
            "recipe": self.recipe.pk,
            "date": self.plan_date,
            "meal_type": "breakfast",
            "servings": 2,
            "user": self.other_user.pk,
        }
        data.update(overrides)
        return data

    def test_week_displays_monday_through_sunday_and_only_current_user_plans(self):
        MealPlan.objects.create(
            user=self.user,
            recipe=self.recipe,
            date=self.plan_date,
            meal_type="breakfast",
            servings=2,
        )
        other_recipe = Recipe.objects.create(
            title="Other user's dinner",
            instructions="Keep it private.",
        )
        MealPlan.objects.create(
            user=self.other_user,
            recipe=other_recipe,
            date=self.plan_date,
            meal_type="breakfast",
            servings=1,
        )
        self.client.force_login(self.user)

        response = self.client.get(reverse("meal_plan_week"), {"week": "2026-12-09"})

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "<h3>Monday</h3>", html=True)
        self.assertContains(response, "<h3>Sunday</h3>", html=True)
        self.assertContains(response, "Roasted vegetable bowl")
        self.assertNotContains(response, "Other user's dinner")

    def test_all_meal_planning_operations_require_login(self):
        plan = MealPlan.objects.create(
            user=self.user,
            recipe=self.recipe,
            date=self.plan_date,
            meal_type="breakfast",
            servings=2,
        )
        paths = (
            reverse("meal_plan_week"),
            reverse("meal_plan_create"),
            reverse("meal_plan_edit", args=[plan.pk]),
            reverse("meal_plan_delete", args=[plan.pk]),
        )

        for path in paths:
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 302)
                self.assertTrue(response.url.startswith(reverse("login")))

    def test_create_edit_and_delete_use_the_authenticated_user(self):
        self.client.force_login(self.user)

        response = self.client.post(
            reverse("meal_plan_create"),
            self.meal_data(),
            follow=True,
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Meal plan saved.")
        plan = MealPlan.objects.get()
        self.assertEqual(plan.user, self.user)
        self.assertEqual(
            response.redirect_chain,
            [(f"{reverse('meal_plan_week')}?week={self.plan_date}", 302)],
        )

        response = self.client.post(
            reverse("meal_plan_edit", args=[plan.pk]),
            self.meal_data(date="2026-12-08", meal_type="lunch", servings=4),
        )

        self.assertEqual(response.status_code, 302)
        plan.refresh_from_db()
        self.assertEqual(plan.user, self.user)
        self.assertEqual(plan.date.isoformat(), "2026-12-08")
        self.assertEqual(plan.meal_type, "lunch")
        self.assertEqual(plan.servings, 4)

        response = self.client.get(reverse("meal_plan_delete", args=[plan.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Remove this meal?")

        response = self.client.post(reverse("meal_plan_delete", args=[plan.pk]))
        self.assertEqual(response.status_code, 302)
        self.assertFalse(MealPlan.objects.filter(pk=plan.pk).exists())

    def test_duplicate_slot_and_invalid_servings_are_rejected(self):
        self.client.force_login(self.user)
        MealPlan.objects.create(
            user=self.user,
            recipe=self.recipe,
            date=self.plan_date,
            meal_type="breakfast",
            servings=2,
        )

        duplicate_response = self.client.post(
            reverse("meal_plan_create"),
            self.meal_data(),
        )
        invalid_response = self.client.post(
            reverse("meal_plan_create"),
            self.meal_data(date="2026-12-08", servings=0),
        )

        self.assertEqual(duplicate_response.status_code, 200)
        self.assertContains(duplicate_response, "already have a planned meal")
        self.assertEqual(invalid_response.status_code, 200)
        self.assertContains(invalid_response, "Servings must be at least one.")
        self.assertEqual(MealPlan.objects.count(), 1)

    def test_users_cannot_edit_or_delete_another_users_plan(self):
        plan = MealPlan.objects.create(
            user=self.user,
            recipe=self.recipe,
            date=self.plan_date,
            meal_type="breakfast",
            servings=2,
        )
        self.client.force_login(self.other_user)

        edit_response = self.client.get(reverse("meal_plan_edit", args=[plan.pk]))
        delete_response = self.client.post(reverse("meal_plan_delete", args=[plan.pk]))

        self.assertEqual(edit_response.status_code, 404)
        self.assertEqual(delete_response.status_code, 404)
        self.assertTrue(MealPlan.objects.filter(pk=plan.pk, user=self.user).exists())


class PantryManagementTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="pantry_owner", password="safe-password")
        self.other_user = User.objects.create_user(username="other_owner", password="safe-password")
        self.ingredient = Ingredient.objects.create(name="Brown rice", category="Grains")
        self.pantry = Pantry.objects.create(user=self.user)
        self.item = PantryItem.objects.create(
            pantry=self.pantry,
            ingredient=self.ingredient,
            quantity="3.50",
            unit="kg",
            expiry_date=timezone.localdate() + timedelta(days=3),
        )

    def item_data(self, **overrides):
        data = {
            "ingredient": self.ingredient.pk,
            "new_ingredient_name": "",
            "new_ingredient_category": "",
            "quantity": "3.50",
            "unit": "kg",
            "low_stock_threshold": "",
            "expiry_date": (timezone.localdate() + timedelta(days=3)).isoformat(),
            "pantry": -1,
        }
        data.update(overrides)
        return data

    def test_pantry_dashboard_searches_filters_and_shows_only_upcoming_owned_items(self):
        self.client.force_login(self.user)
        other_pantry = Pantry.objects.create(user=self.other_user)
        other_ingredient = Ingredient.objects.create(name="Private spice", category="Spices")
        PantryItem.objects.create(
            pantry=other_pantry,
            ingredient=other_ingredient,
            quantity="1.00",
            unit="jar",
            low_stock_threshold="2.00",
        )

        response = self.client.get(
            reverse("pantry_dashboard"),
            {"q": "rice", "category": "Grains"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Brown rice")
        self.assertContains(response, "3.50 kg")
        self.assertContains(response, "Upcoming expiry dates")
        self.assertContains(response, "Expiring Soon")
        self.assertNotContains(response, "Private spice")
        self.assertEqual(response.context["total_items"], 1)
        self.assertEqual(response.context["low_stock_count"], 0)
        self.assertEqual(len(response.context["upcoming_items"]), 1)

    def test_all_pantry_operations_require_login(self):
        paths = (
            reverse("pantry_dashboard"),
            reverse("pantry_item_create"),
            reverse("pantry_item_edit", args=[self.item.pk]),
            reverse("pantry_item_delete", args=[self.item.pk]),
        )

        for path in paths:
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 302)
                self.assertTrue(response.url.startswith(reverse("login")))

    def test_add_existing_and_new_ingredients_without_trusting_submitted_pantry(self):
        self.client.force_login(self.user)

        existing_response = self.client.post(
            reverse("pantry_item_create"),
            self.item_data(quantity="4.25"),
            follow=True,
        )

        self.assertContains(existing_response, "Pantry item added.")
        created_item = PantryItem.objects.get(quantity="4.25")
        self.assertEqual(created_item.pantry, self.pantry)
        self.assertEqual(created_item.ingredient, self.ingredient)

        new_ingredient_response = self.client.post(
            reverse("pantry_item_create"),
            self.item_data(
                ingredient="",
                new_ingredient_name="Chickpeas",
                new_ingredient_category="Legumes",
                quantity="2.00",
                unit="cans",
                expiry_date="",
            ),
        )

        self.assertEqual(new_ingredient_response.status_code, 302)
        chickpeas = Ingredient.objects.get(name="Chickpeas")
        self.assertEqual(chickpeas.category, "Legumes")
        self.assertTrue(
            PantryItem.objects.filter(pantry=self.pantry, ingredient=chickpeas).exists()
        )

        case_duplicate_response = self.client.post(
            reverse("pantry_item_create"),
            self.item_data(
                ingredient="",
                new_ingredient_name="brown rice",
                new_ingredient_category="Changed category",
            ),
        )

        self.assertEqual(case_duplicate_response.status_code, 302)
        self.ingredient.refresh_from_db()
        self.assertEqual(self.ingredient.category, "Grains")
        self.assertEqual(Ingredient.objects.filter(name__iexact="brown rice").count(), 1)

    def test_edit_and_confirmed_delete(self):
        self.client.force_login(self.user)
        updated_expiry = (timezone.localdate() + timedelta(days=10)).isoformat()

        response = self.client.post(
            reverse("pantry_item_edit", args=[self.item.pk]),
            self.item_data(
                quantity="6.25",
                unit="bags",
                expiry_date=updated_expiry,
            ),
        )

        self.assertEqual(response.status_code, 302)
        self.item.refresh_from_db()
        self.assertEqual(str(self.item.quantity), "6.25")
        self.assertEqual(self.item.unit, "bags")
        self.assertEqual(self.item.expiry_date.isoformat(), updated_expiry)
        self.assertTrue(ExpiryAlert.objects.filter(pantry_item=self.item).exists())

        confirmation = self.client.get(reverse("pantry_item_delete", args=[self.item.pk]))
        self.assertEqual(confirmation.status_code, 200)
        self.assertContains(confirmation, "The shared ingredient itself will not be deleted.")

        response = self.client.post(reverse("pantry_item_delete", args=[self.item.pk]))
        self.assertEqual(response.status_code, 302)
        self.assertFalse(PantryItem.objects.filter(pk=self.item.pk).exists())
        self.assertFalse(ExpiryAlert.objects.filter(pantry_item_id=self.item.pk).exists())
        self.assertTrue(Ingredient.objects.filter(pk=self.ingredient.pk).exists())

    def test_users_cannot_edit_or_delete_another_users_pantry_item(self):
        self.client.force_login(self.other_user)

        edit_response = self.client.get(reverse("pantry_item_edit", args=[self.item.pk]))
        delete_response = self.client.post(reverse("pantry_item_delete", args=[self.item.pk]))

        self.assertEqual(edit_response.status_code, 404)
        self.assertEqual(delete_response.status_code, 404)
        self.assertTrue(
            PantryItem.objects.filter(pk=self.item.pk, pantry__user=self.user).exists()
        )

    def test_zero_quantity_is_rejected(self):
        self.client.force_login(self.user)

        response = self.client.post(
            reverse("pantry_item_create"),
            self.item_data(quantity="0"),
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Quantity must be greater than zero.")
        self.assertEqual(PantryItem.objects.count(), 1)

    def test_low_stock_dashboard_includes_below_and_equal_thresholds_only(self):
        below = PantryItem.objects.create(
            pantry=self.pantry,
            ingredient=Ingredient.objects.create(name="Below threshold"),
            quantity="2.00",
            unit="kg",
            low_stock_threshold="3.00",
        )
        equal = PantryItem.objects.create(
            pantry=self.pantry,
            ingredient=Ingredient.objects.create(name="At threshold"),
            quantity="5.00",
            unit="g",
            low_stock_threshold="5.00",
        )
        PantryItem.objects.create(
            pantry=self.pantry,
            ingredient=Ingredient.objects.create(name="Above threshold"),
            quantity="8.00",
            unit="ml",
            low_stock_threshold="4.00",
        )
        PantryItem.objects.create(
            pantry=self.pantry,
            ingredient=Ingredient.objects.create(name="No threshold"),
            quantity="0.10",
            unit="pieces",
        )
        mixed_unit_ingredient = Ingredient.objects.create(name="Mixed units")
        mixed_unit_low = PantryItem.objects.create(
            pantry=self.pantry,
            ingredient=mixed_unit_ingredient,
            quantity="1.00",
            unit="kg",
            low_stock_threshold="2.00",
        )
        mixed_unit_above = PantryItem.objects.create(
            pantry=self.pantry,
            ingredient=mixed_unit_ingredient,
            quantity="1500.00",
            unit="g",
            low_stock_threshold="1000.00",
        )
        self.client.force_login(self.user)

        response = self.client.get(reverse("pantry_dashboard"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["low_stock_count"], 3)
        self.assertEqual(
            {item.pk for item in response.context["low_stock_items"]},
            {below.pk, equal.pk, mixed_unit_low.pk},
        )
        self.assertContains(response, "Below threshold")
        self.assertContains(response, "Current: 2 kg")
        self.assertContains(response, "Threshold: 3 kg")
        self.assertContains(response, "At threshold")
        low_stock_names = {
            item.ingredient.name for item in response.context["low_stock_items"]
        }
        self.assertNotIn("Above threshold", low_stock_names)
        self.assertNotIn("No threshold", low_stock_names)
        self.assertIn("Mixed units", low_stock_names)
        self.assertNotIn(
            mixed_unit_above.pk,
            {item.pk for item in response.context["low_stock_items"]},
        )

    def test_nonpositive_low_stock_threshold_is_rejected(self):
        self.client.force_login(self.user)

        for threshold in ("0", "-1"):
            with self.subTest(threshold=threshold):
                response = self.client.post(
                    reverse("pantry_item_create"),
                    self.item_data(low_stock_threshold=threshold),
                )

                self.assertEqual(response.status_code, 200)
                self.assertIn("low_stock_threshold", response.context["form"].errors)
                self.assertEqual(PantryItem.objects.count(), 1)


class ExpiryAlertTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="expiry_owner", password="safe-password")
        self.other_user = User.objects.create_user(
            username="other_expiry_owner",
            password="safe-password",
        )
        self.pantry = Pantry.objects.create(user=self.user)
        self.item = self.create_item(
            "Expiry test item",
            timezone.localdate() + timedelta(days=3),
        )

    def create_item(self, name, expiry_date):
        ingredient = Ingredient.objects.create(name=name)
        return PantryItem.objects.create(
            pantry=self.pantry,
            ingredient=ingredient,
            quantity="1.00",
            unit="item",
            expiry_date=expiry_date,
        )

    def item_data(self, expiry_date):
        return {
            "ingredient": self.item.ingredient_id,
            "new_ingredient_name": "",
            "new_ingredient_category": "",
            "quantity": "1.00",
            "unit": "item",
            "expiry_date": expiry_date,
        }

    def test_status_boundaries_summary_and_duplicate_alert_prevention(self):
        self.item.delete()
        today = timezone.localdate()
        expected = {
            "Expired food": ("expired", today - timedelta(days=1)),
            "Food expiring today": ("expiring_today", today),
            "Tomorrow food": ("expiring_soon", today + timedelta(days=1)),
            "Seven day food": ("expiring_soon", today + timedelta(days=7)),
            "Safe food": ("safe", today + timedelta(days=8)),
            "Undated food": ("no_expiry_date", None),
        }
        for name, (_, expiry_date) in expected.items():
            self.create_item(name, expiry_date)

        self.client.force_login(self.user)
        response = self.client.get(reverse("expiry_alert_list"))

        self.assertEqual(response.status_code, 200)
        entries = {
            entry["item"].ingredient.name: entry
            for entry in response.context["entries"]
        }
        for name, (status_key, _) in expected.items():
            with self.subTest(food=name):
                self.assertEqual(entries[name]["status_key"], status_key)

        summary = {
            item["key"]: item["count"]
            for item in response.context["summary_counts"]
        }
        self.assertEqual(
            summary,
            {
                "expired": 1,
                "expiring_today": 1,
                "expiring_soon": 2,
                "safe": 1,
                "no_expiry_date": 1,
            },
        )
        self.assertEqual(
            ExpiryAlert.objects.filter(pantry_item__pantry=self.pantry).count(),
            5,
        )
        self.assertEqual(
            entries["Seven day food"]["alert"].alert_date,
            today,
        )

        self.client.get(reverse("expiry_alert_list"))
        self.assertEqual(
            ExpiryAlert.objects.filter(pantry_item__pantry=self.pantry).count(),
            5,
        )

    def test_alert_page_only_shows_the_logged_in_users_pantry(self):
        other_pantry = Pantry.objects.create(user=self.other_user)
        private_ingredient = Ingredient.objects.create(name="Private expiry food")
        private_item = PantryItem.objects.create(
            pantry=other_pantry,
            ingredient=private_ingredient,
            quantity="2.00",
            unit="jars",
            expiry_date=timezone.localdate(),
        )
        ExpiryAlert.objects.create(
            pantry_item=private_item,
            alert_date=timezone.localdate() - timedelta(days=7),
        )

        self.client.force_login(self.user)
        response = self.client.get(reverse("expiry_alert_list"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.item.ingredient.name)
        self.assertNotContains(response, "Private expiry food")
        self.assertEqual(len(response.context["entries"]), 1)

    def test_expiry_date_changes_update_or_remove_the_alert(self):
        self.client.force_login(self.user)
        self.client.get(reverse("expiry_alert_list"))
        alert = ExpiryAlert.objects.get(pantry_item=self.item)
        alert.is_sent = True
        alert.save(update_fields=("is_sent",))

        updated_date = timezone.localdate() + timedelta(days=12)
        response = self.client.post(
            reverse("pantry_item_edit", args=[self.item.pk]),
            self.item_data(updated_date.isoformat()),
        )

        self.assertEqual(response.status_code, 302)
        alert.refresh_from_db()
        self.assertEqual(alert.alert_date, updated_date - timedelta(days=7))
        self.assertFalse(alert.is_sent)

        response = self.client.post(
            reverse("pantry_item_edit", args=[self.item.pk]),
            self.item_data(""),
        )
        self.assertEqual(response.status_code, 302)
        self.assertFalse(ExpiryAlert.objects.filter(pantry_item=self.item).exists())

    def test_expiry_alert_page_requires_login(self):
        response = self.client.get(reverse("expiry_alert_list"))

        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.url.startswith(reverse("login")))


class GroceryManagementTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="grocery_owner", password="safe-password")
        self.other_user = User.objects.create_user(username="other_grocery_owner", password="safe-password")
        self.ingredient = Ingredient.objects.create(name="Milk", category="Dairy")
        self.grocery_list = GroceryList.objects.create(user=self.user, title="Weekly shop")
        self.other_list = GroceryList.objects.create(user=self.other_user, title="Private list")

    def grocery_item_data(self, **overrides):
        data = {
            "ingredient": self.ingredient.pk,
            "new_ingredient_name": "",
            "new_ingredient_category": "",
            "quantity": "2.00",
            "unit": "cartons",
            "estimated_unit_price": "",
            "grocery_list": self.other_list.pk,
            "is_purchased": "on",
        }
        data.update(overrides)
        return data

    def test_all_grocery_operations_require_login(self):
        item = GroceryItem.objects.create(
            grocery_list=self.grocery_list,
            ingredient=self.ingredient,
            quantity="1.00",
            unit="carton",
        )
        paths = (
            reverse("grocery_dashboard"),
            reverse("grocery_list_create"),
            reverse("grocery_list_detail", args=[self.grocery_list.pk]),
            reverse("grocery_item_create", args=[self.grocery_list.pk]),
            reverse("grocery_item_edit", args=[self.grocery_list.pk, item.pk]),
            reverse("grocery_item_delete", args=[self.grocery_list.pk, item.pk]),
            reverse("grocery_list_delete", args=[self.grocery_list.pk]),
        )

        for path in paths:
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 302)
                self.assertTrue(response.url.startswith(reverse("login")))

        response = self.client.post(
            reverse("grocery_transfer_purchased", args=[self.grocery_list.pk])
        )
        self.assertEqual(response.status_code, 302)

    def test_create_list_and_manage_item_status_with_server_owned_parent(self):
        self.client.force_login(self.user)
        response = self.client.post(
            reverse("grocery_list_create"),
            {"title": "Weekend market", "user": self.other_user.pk},
        )

        self.assertEqual(response.status_code, 302)
        created_list = GroceryList.objects.get(title="Weekend market")
        self.assertEqual(created_list.user, self.user)

        response = self.client.post(
            reverse("grocery_item_create", args=[created_list.pk]),
            self.grocery_item_data(),
        )

        self.assertEqual(response.status_code, 302)
        item = GroceryItem.objects.get(grocery_list=created_list)
        self.assertEqual(item.grocery_list, created_list)
        self.assertFalse(item.is_purchased)

        response = self.client.post(
            reverse("grocery_item_purchase", args=[created_list.pk, item.pk]),
            {"is_purchased": "on"},
        )
        self.assertEqual(response.status_code, 302)
        item.refresh_from_db()
        self.assertTrue(item.is_purchased)

        self.client.post(
            reverse("grocery_item_purchase", args=[created_list.pk, item.pk]),
            {},
        )
        item.refresh_from_db()
        self.assertFalse(item.is_purchased)

        response = self.client.post(
            reverse("grocery_item_edit", args=[created_list.pk, item.pk]),
            self.grocery_item_data(quantity="4.50", unit="litres"),
        )
        self.assertEqual(response.status_code, 302)
        item.refresh_from_db()
        self.assertEqual(str(item.quantity), "4.50")
        self.assertEqual(item.unit, "litres")

        confirmation = self.client.get(
            reverse("grocery_item_delete", args=[created_list.pk, item.pk])
        )
        self.assertEqual(confirmation.status_code, 200)
        self.assertContains(confirmation, "Remove Milk?")
        self.client.post(reverse("grocery_item_delete", args=[created_list.pk, item.pk]))
        self.assertFalse(GroceryItem.objects.filter(pk=item.pk).exists())

    def test_estimated_unit_price_is_optional_and_negative_values_are_rejected(self):
        self.client.force_login(self.user)

        unpriced_response = self.client.post(
            reverse("grocery_item_create", args=[self.grocery_list.pk]),
            self.grocery_item_data(),
        )
        self.assertEqual(unpriced_response.status_code, 302)
        unpriced_item = GroceryItem.objects.get(grocery_list=self.grocery_list)
        self.assertIsNone(unpriced_item.estimated_unit_price)
        self.assertIsNone(unpriced_item.estimated_total)

        negative_response = self.client.post(
            reverse("grocery_item_create", args=[self.grocery_list.pk]),
            self.grocery_item_data(estimated_unit_price="-0.01"),
        )
        self.assertEqual(negative_response.status_code, 200)
        self.assertIn(
            "estimated_unit_price",
            negative_response.context["form"].errors,
        )
        self.assertEqual(
            GroceryItem.objects.filter(grocery_list=self.grocery_list).count(),
            1,
        )

        zero_response = self.client.post(
            reverse("grocery_item_create", args=[self.grocery_list.pk]),
            self.grocery_item_data(estimated_unit_price="0.00"),
        )
        self.assertEqual(zero_response.status_code, 302)
        zero_price_item = GroceryItem.objects.get(
            grocery_list=self.grocery_list,
            estimated_unit_price=Decimal("0.00"),
        )
        self.assertEqual(zero_price_item.estimated_total, Decimal("0.0000"))

    def test_estimated_price_can_be_added_and_edited(self):
        item = GroceryItem.objects.create(
            grocery_list=self.grocery_list,
            ingredient=self.ingredient,
            quantity=Decimal("2.00"),
            unit="cartons",
        )
        self.client.force_login(self.user)

        response = self.client.post(
            reverse("grocery_item_edit", args=[self.grocery_list.pk, item.pk]),
            self.grocery_item_data(
                quantity="4.00",
                estimated_unit_price="3.75",
            ),
        )
        self.assertEqual(response.status_code, 302)
        item.refresh_from_db()
        self.assertEqual(item.estimated_unit_price, Decimal("3.75"))
        self.assertEqual(item.estimated_total, Decimal("15.0000"))

        invalid_edit = self.client.post(
            reverse("grocery_item_edit", args=[self.grocery_list.pk, item.pk]),
            self.grocery_item_data(estimated_unit_price="-2.00"),
        )
        self.assertEqual(invalid_edit.status_code, 200)
        item.refresh_from_db()
        self.assertEqual(item.estimated_unit_price, Decimal("3.75"))

    def test_estimated_totals_display_and_stay_scoped_to_the_owner(self):
        GroceryItem.objects.create(
            grocery_list=self.grocery_list,
            ingredient=self.ingredient,
            quantity=Decimal("2.00"),
            unit="cartons",
            estimated_unit_price=Decimal("2.50"),
        )
        GroceryItem.objects.create(
            grocery_list=self.grocery_list,
            ingredient=self.ingredient,
            quantity=Decimal("3.00"),
            unit="cartons",
        )
        GroceryItem.objects.create(
            grocery_list=self.other_list,
            ingredient=self.ingredient,
            quantity=Decimal("100.00"),
            unit="cartons",
            estimated_unit_price=Decimal("100.00"),
        )
        self.client.force_login(self.user)

        dashboard_response = self.client.get(reverse("grocery_dashboard"))
        self.assertEqual(
            dashboard_response.context["estimated_grocery_cost"],
            Decimal("5.0000"),
        )
        self.assertEqual(dashboard_response.context["unpriced_item_count"], 1)
        self.assertContains(dashboard_response, "Estimated total")
        self.assertContains(dashboard_response, "5.00")
        self.assertNotContains(dashboard_response, "10000.00")

        detail_response = self.client.get(
            reverse("grocery_list_detail", args=[self.grocery_list.pk])
        )
        self.assertEqual(
            detail_response.context["estimated_grocery_cost"],
            Decimal("5.0000"),
        )
        self.assertEqual(detail_response.context["unpriced_item_count"], 1)
        self.assertContains(detail_response, "Estimated unit price")
        self.assertContains(detail_response, "Estimated item total")
        self.assertContains(detail_response, "2.50 / cartons")
        self.assertContains(detail_response, "5.00")
        self.assertContains(detail_response, "Not estimated")
        self.assertNotContains(detail_response, "10000.00")

    def test_new_ingredients_are_reused_without_overwriting_shared_category(self):
        self.client.force_login(self.user)

        response = self.client.post(
            reverse("grocery_item_create", args=[self.grocery_list.pk]),
            self.grocery_item_data(
                ingredient="",
                new_ingredient_name="Oats",
                new_ingredient_category="Grains",
                is_purchased="",
            ),
        )
        self.assertEqual(response.status_code, 302)

        response = self.client.post(
            reverse("grocery_item_create", args=[self.grocery_list.pk]),
            self.grocery_item_data(
                ingredient="",
                new_ingredient_name="oats",
                new_ingredient_category="Changed category",
                is_purchased="",
            ),
        )
        self.assertEqual(response.status_code, 302)

        oats = Ingredient.objects.get(name="Oats")
        self.assertEqual(oats.category, "Grains")
        self.assertEqual(Ingredient.objects.filter(name__iexact="oats").count(), 1)
        self.assertEqual(
            GroceryItem.objects.filter(grocery_list=self.grocery_list, ingredient=oats).count(),
            2,
        )

    def test_search_filter_and_item_counts_are_list_scoped(self):
        oats = Ingredient.objects.create(name="Oats", category="Grains")
        GroceryItem.objects.create(
            grocery_list=self.grocery_list,
            ingredient=self.ingredient,
            quantity="1.00",
            unit="carton",
            is_purchased=True,
        )
        GroceryItem.objects.create(
            grocery_list=self.grocery_list,
            ingredient=oats,
            quantity="2.00",
            unit="bags",
            is_purchased=False,
        )
        other_ingredient = Ingredient.objects.create(name="Private tea", category="Drinks")
        GroceryItem.objects.create(
            grocery_list=self.other_list,
            ingredient=other_ingredient,
            quantity="1.00",
            unit="box",
        )
        self.client.force_login(self.user)

        response = self.client.get(
            reverse("grocery_list_detail", args=[self.grocery_list.pk]),
            {"q": "oat", "category": "Grains", "status": "pending"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Oats")
        self.assertNotContains(response, "Private tea")
        self.assertEqual(response.context["total_items"], 2)
        self.assertEqual(response.context["purchased_count"], 1)
        self.assertEqual(response.context["pending_count"], 1)

    def test_transfer_is_atomic_repeat_safe_and_removes_transferred_list_items(self):
        pantry = Pantry.objects.create(user=self.user)
        GroceryItem.objects.create(
            grocery_list=self.grocery_list,
            ingredient=self.ingredient,
            quantity="2.00",
            unit="cartons",
            is_purchased=True,
        )
        oats = Ingredient.objects.create(name="Oats", category="Grains")
        GroceryItem.objects.create(
            grocery_list=self.grocery_list,
            ingredient=oats,
            quantity="3.00",
            unit="bags",
            is_purchased=True,
        )
        pending_item = GroceryItem.objects.create(
            grocery_list=self.grocery_list,
            ingredient=self.ingredient,
            quantity="1.00",
            unit="carton",
            is_purchased=False,
        )
        self.client.force_login(self.user)
        transfer_url = reverse("grocery_transfer_purchased", args=[self.grocery_list.pk])

        response = self.client.post(transfer_url, follow=True)

        self.assertContains(response, "2 purchased item(s) transferred to your pantry")
        self.assertEqual(PantryItem.objects.filter(pantry=pantry).count(), 2)
        self.assertEqual(
            GroceryItem.objects.filter(grocery_list=self.grocery_list, is_purchased=True).count(),
            0,
        )
        self.assertTrue(GroceryItem.objects.filter(pk=pending_item.pk).exists())

        repeated_response = self.client.post(transfer_url, follow=True)
        self.assertContains(repeated_response, "There are no purchased items to transfer.")
        self.assertEqual(PantryItem.objects.filter(pantry=pantry).count(), 2)

    def test_transfer_button_stays_visible_and_activates_when_items_are_purchased(self):
        item = GroceryItem.objects.create(
            grocery_list=self.grocery_list,
            ingredient=self.ingredient,
            quantity="1.00",
            unit="carton",
            is_purchased=False,
        )
        self.client.force_login(self.user)
        detail_url = reverse("grocery_list_detail", args=[self.grocery_list.pk])

        response = self.client.get(detail_url)

        self.assertContains(
            response,
            '<button class="btn grocery-transfer-button" type="submit" disabled>',
            html=False,
        )
        self.assertContains(response, "Transfer purchased items to Pantry")
        self.assertContains(response, "Mark an item as purchased to enable transfer.")

        item.is_purchased = True
        item.save(update_fields=["is_purchased"])
        response = self.client.get(detail_url)

        self.assertContains(response, "Transfer purchased items to Pantry (1)")
        self.assertNotContains(
            response,
            '<button class="btn grocery-transfer-button" type="submit" disabled>',
            html=False,
        )
        self.assertContains(
            response,
            reverse("grocery_transfer_purchased", args=[self.grocery_list.pk]),
        )

    def test_list_delete_confirmation_and_other_user_access_are_scoped(self):
        item = GroceryItem.objects.create(
            grocery_list=self.grocery_list,
            ingredient=self.ingredient,
            quantity="1.00",
            unit="carton",
        )
        self.client.force_login(self.other_user)

        self.assertEqual(
            self.client.get(reverse("grocery_list_detail", args=[self.grocery_list.pk])).status_code,
            404,
        )
        for url in (
            reverse("grocery_item_create", args=[self.grocery_list.pk]),
            reverse("grocery_item_edit", args=[self.grocery_list.pk, item.pk]),
            reverse("grocery_item_delete", args=[self.grocery_list.pk, item.pk]),
            reverse("grocery_list_delete", args=[self.grocery_list.pk]),
            reverse("grocery_transfer_purchased", args=[self.grocery_list.pk]),
        ):
            with self.subTest(url=url):
                response = self.client.post(url, {})
                self.assertEqual(response.status_code, 404)

        self.client.force_login(self.user)
        confirmation = self.client.get(reverse("grocery_list_delete", args=[self.grocery_list.pk]))
        self.assertEqual(confirmation.status_code, 200)
        self.assertContains(confirmation, "all of its items")
        self.client.post(reverse("grocery_list_delete", args=[self.grocery_list.pk]))
        self.assertFalse(GroceryList.objects.filter(pk=self.grocery_list.pk).exists())
        self.assertFalse(GroceryItem.objects.filter(pk=item.pk).exists())


class PurchaseManagementTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="purchase_owner",
            password="safe-password",
        )
        self.other_user = User.objects.create_user(
            username="other_purchase_owner",
            password="safe-password",
        )
        self.ingredient = Ingredient.objects.create(name="Milk")
        self.other_ingredient = Ingredient.objects.create(name="Tea")
        self.grocery_list = GroceryList.objects.create(
            user=self.user,
            title="Purchase list",
        )
        self.other_list = GroceryList.objects.create(
            user=self.other_user,
            title="Other user's list",
        )
        self.item = GroceryItem.objects.create(
            grocery_list=self.grocery_list,
            ingredient=self.ingredient,
            quantity=Decimal("1.50"),
            unit="cartons",
            estimated_unit_price=Decimal("20.00"),
            is_purchased=True,
        )
        self.second_item = GroceryItem.objects.create(
            grocery_list=self.grocery_list,
            ingredient=self.other_ingredient,
            quantity=Decimal("2.00"),
            unit="boxes",
            is_purchased=True,
        )
        self.pending_item = GroceryItem.objects.create(
            grocery_list=self.grocery_list,
            ingredient=self.ingredient,
            quantity=Decimal("1.00"),
            unit="carton",
            is_purchased=False,
        )
        self.other_item = GroceryItem.objects.create(
            grocery_list=self.other_list,
            ingredient=self.other_ingredient,
            quantity=Decimal("99.00"),
            unit="boxes",
            is_purchased=True,
        )

    def purchase_data(self, **overrides):
        data = {
            f"include_item_{self.item.pk}": "on",
            f"actual_unit_price_{self.item.pk}": "2.33",
            f"include_item_{self.second_item.pk}": "on",
            f"actual_unit_price_{self.second_item.pk}": "0.55",
            "discount_amount": "0.60",
            "payment_method": "Card",
        }
        data.update(overrides)
        return data

    def create_purchase(self, *, user=None, subtotal="4.60", discount="0.60", total="4.00"):
        return Purchase.objects.create(
            user=user or self.user,
            subtotal=Decimal(subtotal),
            discount_amount=Decimal(discount),
            final_total=Decimal(total),
            payment_method="Card",
        )

    def test_dashboard_navigation_opens_purchase_history(self):
        self.client.force_login(self.user)

        dashboard_response = self.client.get(reverse("dashboard"))
        self.assertContains(
            dashboard_response,
            f'href="{reverse("purchase_history")}"',
            html=False,
        )
        self.assertContains(dashboard_response, "Purchase History")

        history_response = self.client.get(reverse("purchase_history"))
        self.assertEqual(history_response.status_code, 200)
        self.assertContains(history_response, "Purchase History")

    def test_purchase_creation_snapshots_actual_prices_and_calculates_totals(self):
        self.client.force_login(self.user)
        form_url = reverse("purchase_create", args=[self.grocery_list.pk])
        list_response = self.client.get(
            reverse("grocery_list_detail", args=[self.grocery_list.pk])
        )
        self.assertContains(list_response, "Record Purchase (2)")

        get_response = self.client.get(form_url)
        self.assertEqual(get_response.status_code, 200)
        self.assertContains(get_response, "Enter actual price")
        self.assertNotContains(get_response, 'value="20.00"')

        response = self.client.post(form_url, self.purchase_data())

        self.assertEqual(response.status_code, 302)
        purchase = Purchase.objects.get(user=self.user)
        self.assertEqual(purchase.subtotal, Decimal("4.60"))
        self.assertEqual(purchase.discount_amount, Decimal("0.60"))
        self.assertEqual(purchase.final_total, Decimal("4.00"))
        self.assertEqual(purchase.payment_method, "Card")
        self.assertIsNotNone(purchase.purchase_date)

        lines = list(purchase.items.order_by("item_name"))
        self.assertEqual(len(lines), 2)
        milk_line = next(line for line in lines if line.item_name == "Milk")
        tea_line = next(line for line in lines if line.item_name == "Tea")
        self.assertEqual(milk_line.quantity, Decimal("1.50"))
        self.assertEqual(milk_line.unit, "cartons")
        self.assertEqual(milk_line.actual_unit_price, Decimal("2.33"))
        self.assertEqual(milk_line.line_total, Decimal("3.50"))
        self.assertEqual(tea_line.actual_unit_price, Decimal("0.55"))
        self.assertEqual(tea_line.line_total, Decimal("1.10"))
        self.assertNotEqual(milk_line.actual_unit_price, self.item.estimated_unit_price)
        self.ingredient.name = "Renamed Milk"
        self.ingredient.save(update_fields=["name"])
        milk_line.refresh_from_db()
        self.assertEqual(milk_line.item_name, "Milk")
        self.assertTrue(GroceryItem.objects.filter(pk=self.item.pk, is_purchased=True).exists())
        self.assertTrue(GroceryItem.objects.filter(pk=self.second_item.pk).exists())
        self.assertTrue(GroceryItem.objects.filter(pk=self.pending_item.pk).exists())
        self.assertFalse(PurchaseItem.objects.filter(source_grocery_item=self.pending_item).exists())
        self.assertEqual(BudgetExpense.objects.count(), 0)

    def test_purchase_rejects_empty_selection_invalid_prices_and_excess_discount(self):
        self.client.force_login(self.user)
        form_url = reverse("purchase_create", args=[self.grocery_list.pk])

        empty_response = self.client.post(
            form_url,
            {"payment_method": "Cash", "discount_amount": "0.00"},
        )
        self.assertEqual(empty_response.status_code, 200)
        self.assertContains(empty_response, "Select at least one purchased item.")
        self.assertEqual(Purchase.objects.count(), 0)

        invalid_price_response = self.client.post(
            form_url,
            self.purchase_data(**{f"actual_unit_price_{self.item.pk}": "-0.01"}),
        )
        self.assertEqual(invalid_price_response.status_code, 200)
        self.assertIn(
            f"actual_unit_price_{self.item.pk}",
            invalid_price_response.context["form"].errors,
        )
        self.assertEqual(Purchase.objects.count(), 0)

        missing_price_data = self.purchase_data()
        missing_price_data[f"actual_unit_price_{self.item.pk}"] = ""
        missing_price_response = self.client.post(form_url, missing_price_data)
        self.assertEqual(missing_price_response.status_code, 200)
        self.assertContains(missing_price_response, "Enter the actual unit price.")
        self.assertEqual(Purchase.objects.count(), 0)

        excess_discount_response = self.client.post(
            form_url,
            self.purchase_data(discount_amount="4.61"),
        )
        self.assertEqual(excess_discount_response.status_code, 200)
        self.assertContains(
            excess_discount_response,
            "Discount cannot exceed the purchase subtotal.",
        )
        self.assertEqual(Purchase.objects.count(), 0)

    def test_prevent_duplicate_purchase_recording(self):
        self.client.force_login(self.user)
        form_url = reverse("purchase_create", args=[self.grocery_list.pk])

        first_response = self.client.post(form_url, self.purchase_data())
        self.assertEqual(first_response.status_code, 302)
        self.assertEqual(Purchase.objects.count(), 1)

        repeated_response = self.client.post(form_url, self.purchase_data())
        self.assertEqual(repeated_response.status_code, 200)
        self.assertContains(
            repeated_response,
            "There are no purchased items available to record.",
        )
        self.assertEqual(Purchase.objects.count(), 1)

    def test_purchase_history_and_detail_require_login_and_are_user_scoped(self):
        purchase = self.create_purchase()
        PurchaseItem.objects.create(
            purchase=purchase,
            item_name="Milk snapshot",
            quantity=Decimal("1.00"),
            unit="carton",
            actual_unit_price=Decimal("4.60"),
            line_total=Decimal("4.60"),
        )
        history_url = reverse("purchase_history")
        detail_url = reverse("purchase_detail", args=[purchase.pk])
        record_url = reverse("purchase_create", args=[self.grocery_list.pk])

        for path in (history_url, detail_url, record_url):
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 302)
                self.assertTrue(response.url.startswith(reverse("login")))

        self.client.force_login(self.user)
        self.assertContains(self.client.get(history_url), "Card")
        self.assertContains(self.client.get(detail_url), "4.60")

        self.client.force_login(self.other_user)
        other_history = self.client.get(history_url)
        self.assertEqual(other_history.status_code, 200)
        self.assertNotContains(other_history, "Card")
        self.assertEqual(self.client.get(detail_url).status_code, 404)

        self.client.force_login(self.user)
        tampered_data = {
            f"include_item_{self.other_item.pk}": "on",
            f"actual_unit_price_{self.other_item.pk}": "0.01",
            "discount_amount": "0.00",
            "payment_method": "Cash",
        }
        tampered_response = self.client.post(record_url, tampered_data)
        self.assertEqual(tampered_response.status_code, 200)
        self.assertEqual(Purchase.objects.filter(user=self.user).count(), 1)

        self.client.force_login(self.user)
        self.assertEqual(
            self.client.get(
                reverse("purchase_create", args=[self.other_list.pk])
            ).status_code,
            404,
        )

    def test_purchase_snapshots_survive_transfer_to_pantry(self):
        self.client.force_login(self.user)
        form_url = reverse("purchase_create", args=[self.grocery_list.pk])
        self.client.post(
            form_url,
            self.purchase_data(
                **{
                    f"include_item_{self.second_item.pk}": "",
                    f"actual_unit_price_{self.second_item.pk}": "",
                }
            ),
        )
        purchase_item = PurchaseItem.objects.get(
            source_grocery_item=self.item,
        )
        self.assertEqual(purchase_item.item_name, "Milk")

        transfer_response = self.client.post(
            reverse("grocery_transfer_purchased", args=[self.grocery_list.pk])
        )

        self.assertEqual(transfer_response.status_code, 302)
        self.assertFalse(GroceryItem.objects.filter(pk=self.item.pk).exists())
        purchase_item.refresh_from_db()
        self.assertIsNone(purchase_item.source_grocery_item)
        self.assertEqual(purchase_item.item_name, "Milk")
        self.assertEqual(purchase_item.quantity, Decimal("1.50"))
        self.assertEqual(purchase_item.actual_unit_price, Decimal("2.33"))
        self.assertEqual(purchase_item.line_total, Decimal("3.50"))
        self.assertEqual(PantryItem.objects.filter(pantry__user=self.user).count(), 2)

    def test_record_purchase_form_protects_csrf(self):
        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(self.user)
        form_url = reverse("purchase_create", args=[self.grocery_list.pk])

        response = csrf_client.post(form_url, self.purchase_data())

        self.assertEqual(response.status_code, 403)
        self.assertEqual(Purchase.objects.count(), 0)


class LeftoverManagementTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="leftover_owner", password="safe-password")
        self.other_user = User.objects.create_user(
            username="other_leftover_owner",
            password="safe-password",
        )
        self.recipe = Recipe.objects.create(
            title="Vegetable soup",
            instructions="Simmer the vegetables.",
        )

    def create_leftover(
        self,
        food_name,
        *,
        user=None,
        use_by_date=None,
        status="available",
    ):
        return Leftover.objects.create(
            user=user or self.user,
            recipe=self.recipe,
            food_name=food_name,
            quantity="2.00",
            unit="portions",
            stored_date=timezone.localdate() - timedelta(days=1),
            use_by_date=use_by_date,
            status=status,
        )

    def leftover_data(self, **overrides):
        data = {
            "food_name": "Vegetable soup portions",
            "recipe": self.recipe.pk,
            "quantity": "2.50",
            "unit": "portions",
            "stored_date": timezone.localdate().isoformat(),
            "use_by_date": (timezone.localdate() + timedelta(days=3)).isoformat(),
            "status": "available",
            "notes": "Keep covered.",
            "user": self.other_user.pk,
        }
        data.update(overrides)
        return data

    def test_all_leftover_pages_require_login(self):
        leftover = self.create_leftover(
            "Private soup",
            use_by_date=timezone.localdate() + timedelta(days=2),
        )
        paths = (
            reverse("leftover_dashboard"),
            reverse("leftover_create"),
            reverse("leftover_edit", args=[leftover.pk]),
            reverse("leftover_delete", args=[leftover.pk]),
        )

        for path in paths:
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 302)
                self.assertTrue(response.url.startswith(reverse("login")))

    def test_create_list_edit_and_confirmed_delete(self):
        self.client.force_login(self.user)
        response = self.client.post(
            reverse("leftover_create"),
            self.leftover_data(),
        )

        self.assertEqual(response.status_code, 302)
        leftover = Leftover.objects.get(food_name="Vegetable soup portions")
        self.assertEqual(leftover.user, self.user)
        self.assertEqual(leftover.recipe, self.recipe)
        self.assertEqual(str(leftover.quantity), "2.50")

        response = self.client.get(
            reverse("leftover_dashboard"),
            {"search": "soup"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Vegetable soup portions")
        self.assertContains(response, "Expiring Soon")

        response = self.client.post(
            reverse("leftover_edit", args=[leftover.pk]),
            self.leftover_data(
                food_name="Consumed vegetable soup",
                status="consumed",
            ),
        )
        self.assertEqual(response.status_code, 302)
        leftover.refresh_from_db()
        self.assertEqual(leftover.food_name, "Consumed vegetable soup")
        self.assertEqual(leftover.status, "consumed")
        self.assertEqual(leftover.user, self.user)

        confirmation = self.client.get(
            reverse("leftover_delete", args=[leftover.pk])
        )
        self.assertEqual(confirmation.status_code, 200)
        self.assertContains(confirmation, "Delete Consumed vegetable soup?")
        response = self.client.post(reverse("leftover_delete", args=[leftover.pk]))
        self.assertEqual(response.status_code, 302)
        self.assertFalse(Leftover.objects.filter(pk=leftover.pk).exists())

    def test_other_users_cannot_view_edit_or_delete_leftovers(self):
        leftover = self.create_leftover(
            "Owner-only leftovers",
            use_by_date=timezone.localdate() + timedelta(days=2),
        )
        self.client.force_login(self.other_user)

        self.assertNotContains(
            self.client.get(reverse("leftover_dashboard")),
            "Owner-only leftovers",
        )
        for method, url in (
            ("get", reverse("leftover_edit", args=[leftover.pk])),
            ("get", reverse("leftover_delete", args=[leftover.pk])),
            ("post", reverse("leftover_edit", args=[leftover.pk])),
            ("post", reverse("leftover_delete", args=[leftover.pk])),
        ):
            with self.subTest(method=method, url=url):
                response = getattr(self.client, method)(url, {})
                self.assertEqual(response.status_code, 404)

        leftover.refresh_from_db()
        self.assertEqual(leftover.food_name, "Owner-only leftovers")
        self.assertEqual(leftover.user, self.user)

    def test_quantity_and_use_by_date_validation(self):
        self.client.force_login(self.user)
        base_data = self.leftover_data()

        response = self.client.post(
            reverse("leftover_create"),
            {**base_data, "quantity": "0"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Quantity must be greater than zero.")
        self.assertEqual(Leftover.objects.count(), 0)

        response = self.client.post(
            reverse("leftover_create"),
            {
                **base_data,
                "stored_date": timezone.localdate().isoformat(),
                "use_by_date": (timezone.localdate() - timedelta(days=1)).isoformat(),
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response,
            "Use-by date cannot be earlier than the stored date.",
        )
        self.assertEqual(Leftover.objects.count(), 0)

        optional_date_form = LeftoverForm(
            {
                **base_data,
                "use_by_date": "",
            }
        )
        self.assertTrue(optional_date_form.is_valid(), optional_date_form.errors)

    def test_search_and_status_filters_are_user_scoped(self):
        today = timezone.localdate()
        self.create_leftover("Apple crumble", use_by_date=today + timedelta(days=3))
        self.create_leftover(
            "Consumed soup",
            use_by_date=today + timedelta(days=3),
            status="consumed",
        )
        self.create_leftover("Expired stew", use_by_date=today - timedelta(days=1))
        self.create_leftover(
            "Discarded rice",
            use_by_date=today + timedelta(days=3),
            status="discarded",
        )
        self.create_leftover(
            "Other user's apple",
            user=self.other_user,
            use_by_date=today + timedelta(days=3),
        )
        self.client.force_login(self.user)

        search_response = self.client.get(
            reverse("leftover_dashboard"),
            {"search": "apple"},
        )
        self.assertContains(search_response, "Apple crumble")
        self.assertNotContains(search_response, "Other user's apple")
        self.assertNotContains(search_response, "Expired stew")

        consumed_response = self.client.get(
            reverse("leftover_dashboard"),
            {"status": "consumed"},
        )
        self.assertContains(consumed_response, "Consumed soup")
        self.assertNotContains(consumed_response, "Apple crumble")

        expired_response = self.client.get(
            reverse("leftover_dashboard"),
            {"status": "expired"},
        )
        self.assertContains(expired_response, "Expired stew")
        self.assertNotContains(expired_response, "Consumed soup")

        soon_response = self.client.get(
            reverse("leftover_dashboard"),
            {"status": "expiring_soon"},
        )
        self.assertContains(soon_response, "Apple crumble")
        self.assertNotContains(soon_response, "Expired stew")

    def test_expiry_status_boundaries_and_no_expiry_date(self):
        today = timezone.localdate()
        expected = {
            "Yesterday's food": ("expired", today - timedelta(days=1)),
            "Today's food": ("expiring-today", today),
            "Tomorrow's food": ("expiring-soon", today + timedelta(days=1)),
            "Seven-day food": ("expiring-soon", today + timedelta(days=7)),
            "Eight-day food": ("safe", today + timedelta(days=8)),
            "Undated food": ("no-expiry-date", None),
        }
        for name, (_, use_by_date) in expected.items():
            self.create_leftover(name, use_by_date=use_by_date)

        self.client.force_login(self.user)
        response = self.client.get(reverse("leftover_dashboard"))
        self.assertEqual(response.status_code, 200)

        statuses = {
            item.food_name: item.expiry_status_key
            for item in response.context["leftovers"]
        }
        for name, (status_key, _) in expected.items():
            with self.subTest(food=name):
                self.assertEqual(statuses[name], status_key)

        summary = {
            item["key"]: item["count"]
            for item in response.context["summary_counts"]
        }
        self.assertEqual(summary["expiring-soon"], 2)
        self.assertEqual(summary["expired"], 1)

    def test_dashboard_available_leftover_count_is_user_scoped(self):
        self.create_leftover(
            "My available leftovers",
            use_by_date=timezone.localdate() + timedelta(days=3),
        )
        self.create_leftover(
            "My consumed leftovers",
            use_by_date=timezone.localdate() + timedelta(days=3),
            status="consumed",
        )
        self.create_leftover(
            "Another user's available leftovers",
            user=self.other_user,
            use_by_date=timezone.localdate() + timedelta(days=3),
        )
        self.client.force_login(self.user)

        response = self.client.get(reverse("dashboard"))

        self.assertEqual(response.context["total_leftovers"], 1)


class BudgetManagementTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="budget_owner", password="safe-password")
        self.other_user = User.objects.create_user(
            username="other_budget_owner",
            password="safe-password",
        )
        self.today = timezone.localdate()
        self.budget = Budget.objects.create(
            user=self.user,
            title="Household budget",
            month=self.today.month,
            year=self.today.year,
            total_amount="500.00",
        )

    def create_budget(self, *, user=None, month=None, year=None, amount="500.00", title="Test budget"):
        return Budget.objects.create(
            user=user or self.user,
            title=title,
            month=month or self.today.month,
            year=year or self.today.year,
            total_amount=amount,
        )

    def create_expense(self, description, amount="25.00", expense_date=None, budget=None):
        return BudgetExpense.objects.create(
            budget=budget or self.budget,
            description=description,
            amount=amount,
            expense_date=expense_date or self.today,
        )

    def budget_data(self, **overrides):
        data = {
            "title": "Household budget",
            "month": self.today.month,
            "year": self.today.year,
            "total_amount": "500.00",
            "user": self.other_user.pk,
        }
        data.update(overrides)
        return data

    def expense_data(self, **overrides):
        data = {
            "description": "Weekly groceries",
            "amount": "45.25",
            "expense_date": self.today.isoformat(),
            "budget": self.budget.pk,
        }
        data.update(overrides)
        return data

    def test_all_budget_pages_require_login(self):
        expense = self.create_expense("Test expense")
        paths = (
            reverse("budget_dashboard"),
            reverse("budget_create"),
            reverse("budget_detail", args=[self.budget.pk]),
            reverse("budget_edit", args=[self.budget.pk]),
            reverse("budget_delete", args=[self.budget.pk]),
            reverse("budget_expense_create", args=[self.budget.pk]),
            reverse(
                "budget_expense_edit",
                args=[self.budget.pk, expense.pk],
            ),
            reverse(
                "budget_expense_delete",
                args=[self.budget.pk, expense.pk],
            ),
        )
        for path in paths:
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 302)
                self.assertTrue(response.url.startswith(reverse("login")))

    def test_budget_create_edit_delete_and_duplicate_period_prevention(self):
        self.client.force_login(self.user)
        next_month = self.today.month % 12 + 1
        next_year = self.today.year + (1 if self.today.month == 12 else 0)
        data = self.budget_data(
            title="Travel budget",
            month=next_month,
            year=next_year,
            total_amount="800.00",
        )

        response = self.client.post(reverse("budget_create"), data)
        self.assertEqual(response.status_code, 302)
        budget = Budget.objects.get(title="Travel budget")
        self.assertEqual(budget.user, self.user)

        duplicate_response = self.client.post(
            reverse("budget_create"),
            {
                **data,
                "title": "Duplicate budget",
            },
        )
        self.assertEqual(duplicate_response.status_code, 200)
        self.assertContains(
            duplicate_response,
            "A budget already exists for this month and year.",
        )
        self.assertEqual(
            Budget.objects.filter(
                user=self.user,
                month=next_month,
                year=next_year,
            ).count(),
            1,
        )

        response = self.client.post(
            reverse("budget_edit", args=[budget.pk]),
            {
                **data,
                "title": "Updated travel budget",
                "total_amount": "900.00",
            },
        )
        self.assertEqual(response.status_code, 302)
        budget.refresh_from_db()
        self.assertEqual(budget.title, "Updated travel budget")
        self.assertEqual(budget.total_amount, Decimal("900.00"))

        confirmation = self.client.get(reverse("budget_delete", args=[budget.pk]))
        self.assertEqual(confirmation.status_code, 200)
        self.assertContains(confirmation, "Delete Updated travel budget?")
        response = self.client.post(reverse("budget_delete", args=[budget.pk]))
        self.assertEqual(response.status_code, 302)
        self.assertFalse(Budget.objects.filter(pk=budget.pk).exists())

    def test_budget_amount_and_month_are_validated(self):
        self.client.force_login(self.user)
        next_month = self.today.month % 12 + 1
        next_year = self.today.year + (1 if self.today.month == 12 else 0)

        response = self.client.post(
            reverse("budget_create"),
            self.budget_data(
                month=next_month,
                year=next_year,
                total_amount="0",
            ),
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Budget amount must be greater than zero.")

        response = self.client.post(
            reverse("budget_create"),
            self.budget_data(
                month=13,
                year=next_year,
                total_amount="100.00",
            ),
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Month must be between 1 and 12.")
        self.assertEqual(Budget.objects.filter(user=self.user).count(), 1)

    def test_expense_create_edit_delete_and_period_validation(self):
        self.client.force_login(self.user)
        add_url = reverse("budget_expense_create", args=[self.budget.pk])
        response = self.client.post(add_url, self.expense_data())

        self.assertEqual(response.status_code, 302)
        expense = BudgetExpense.objects.get(description="Weekly groceries")
        self.assertEqual(expense.budget, self.budget)

        response = self.client.post(
            reverse("budget_expense_edit", args=[self.budget.pk, expense.pk]),
            self.expense_data(
                description="Market groceries",
                amount="65.75",
            ),
        )
        self.assertEqual(response.status_code, 302)
        expense.refresh_from_db()
        self.assertEqual(expense.description, "Market groceries")
        self.assertEqual(expense.amount, Decimal("65.75"))

        previous_month_day = self.today.replace(day=1) - timedelta(days=1)
        invalid_response = self.client.post(
            add_url,
            self.expense_data(expense_date=previous_month_day.isoformat()),
        )
        self.assertEqual(invalid_response.status_code, 200)
        self.assertContains(
            invalid_response,
            "Expense date must be within the budget month and year.",
        )
        self.assertEqual(BudgetExpense.objects.count(), 1)

        confirmation = self.client.get(
            reverse("budget_expense_delete", args=[self.budget.pk, expense.pk])
        )
        self.assertEqual(confirmation.status_code, 200)
        self.assertContains(confirmation, "Delete Market groceries?")
        response = self.client.post(
            reverse("budget_expense_delete", args=[self.budget.pk, expense.pk])
        )
        self.assertEqual(response.status_code, 302)
        self.assertFalse(BudgetExpense.objects.filter(pk=expense.pk).exists())

    def test_expense_amount_must_be_positive(self):
        self.client.force_login(self.user)
        response = self.client.post(
            reverse("budget_expense_create", args=[self.budget.pk]),
            self.expense_data(amount="0"),
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Expense amount must be greater than zero.")
        self.assertEqual(BudgetExpense.objects.count(), 0)

    def test_budget_metrics_chart_and_over_budget_warning(self):
        self.budget.total_amount = Decimal("100.00")
        self.budget.save(update_fields=["total_amount"])
        self.create_expense("Market", "70.00")
        self.create_expense("Bakery", "50.00")
        self.client.force_login(self.user)

        response = self.client.get(
            reverse("budget_dashboard"),
            {"month": str(self.today.month), "year": str(self.today.year)},
        )

        self.assertEqual(response.status_code, 200)
        metrics = response.context["budget_metrics"]
        self.assertEqual(metrics["total_budget"], Decimal("100.00"))
        self.assertEqual(metrics["total_spent"], Decimal("120.00"))
        self.assertEqual(metrics["remaining_balance"], Decimal("-20.00"))
        self.assertEqual(metrics["usage_percentage"], Decimal("120.0"))
        self.assertTrue(metrics["over_budget"])
        self.assertEqual(metrics["over_budget_amount"], Decimal("20.00"))
        self.assertContains(response, "Over budget.")
        self.assertEqual(len(response.context["monthly_chart"]), 1)
        self.assertEqual(response.context["yearly_expense_total"], Decimal("120.00"))

    def test_main_dashboard_budget_summary_is_user_scoped(self):
        self.budget.total_amount = Decimal("200.00")
        self.budget.save(update_fields=["total_amount"])
        self.create_expense("My expense", "40.00")
        other_budget = self.create_budget(
            user=self.other_user,
            title="Private budget",
            amount="900.00",
        )
        self.create_expense(
            "Private expense",
            "800.00",
            budget=other_budget,
        )
        self.client.force_login(self.user)

        response = self.client.get(reverse("dashboard"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Current Month Budget")
        self.assertEqual(response.context["current_budget"].pk, self.budget.pk)
        self.assertEqual(
            response.context["current_budget_metrics"]["total_spent"],
            Decimal("40.00"),
        )

    def test_zero_budget_is_handled_without_division_error(self):
        zero_budget = self.create_budget(
            month=self.today.month % 12 + 1,
            year=self.today.year + (1 if self.today.month == 12 else 0),
            amount="0.00",
            title="Legacy zero budget",
        )
        self.client.force_login(self.user)

        response = self.client.get(
            reverse("budget_detail", args=[zero_budget.pk])
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["metrics"]["usage_percentage"], Decimal("0.0"))
        self.assertFalse(response.context["metrics"]["over_budget"])

    def test_expense_search_and_date_filter(self):
        target = self.create_expense("Fresh produce", "20.00")
        other_date = self.today - timedelta(days=1)
        self.create_expense("Coffee", "8.00", other_date)
        other_budget = self.create_budget(
            user=self.other_user,
            title="Private budget",
        )
        self.create_expense(
            "Private expense",
            "99.00",
            self.today,
            budget=other_budget,
        )
        self.client.force_login(self.user)
        detail_url = reverse("budget_detail", args=[self.budget.pk])

        search_response = self.client.get(detail_url, {"search": "produce"})
        self.assertContains(search_response, "Fresh produce")
        self.assertNotContains(search_response, "Coffee")
        self.assertNotContains(search_response, "Private expense")

        date_response = self.client.get(
            detail_url,
            {"expense_date": other_date.isoformat()},
        )
        self.assertContains(date_response, "Coffee")
        self.assertNotContains(date_response, "Fresh produce")
        self.assertEqual(target.budget, self.budget)

    def test_cross_user_budget_and_expense_access_is_blocked(self):
        expense = self.create_expense("Owner expense")
        self.client.force_login(self.other_user)

        paths = (
            reverse("budget_detail", args=[self.budget.pk]),
            reverse("budget_edit", args=[self.budget.pk]),
            reverse("budget_delete", args=[self.budget.pk]),
            reverse("budget_expense_create", args=[self.budget.pk]),
            reverse(
                "budget_expense_edit",
                args=[self.budget.pk, expense.pk],
            ),
            reverse(
                "budget_expense_delete",
                args=[self.budget.pk, expense.pk],
            ),
        )
        for path in paths:
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 404)

        post_cases = (
            (
                reverse("budget_edit", args=[self.budget.pk]),
                self.budget_data(title="Unauthorized update"),
            ),
            (reverse("budget_delete", args=[self.budget.pk]), {}),
            (
                reverse(
                    "budget_expense_edit",
                    args=[self.budget.pk, expense.pk],
                ),
                self.expense_data(description="Unauthorized update"),
            ),
            (
                reverse(
                    "budget_expense_delete",
                    args=[self.budget.pk, expense.pk],
                ),
                {},
            ),
        )
        for path, data in post_cases:
            with self.subTest(path=path):
                response = self.client.post(path, data)
                self.assertEqual(response.status_code, 404)

        response = self.client.post(
            reverse("budget_expense_create", args=[self.budget.pk]),
            self.expense_data(description="Unauthorized expense"),
        )
        self.assertEqual(response.status_code, 404)
        self.assertFalse(
            BudgetExpense.objects.filter(description="Unauthorized expense").exists()
        )
        self.budget.refresh_from_db()
        expense.refresh_from_db()
        self.assertEqual(self.budget.title, "Household budget")
        self.assertEqual(expense.description, "Owner expense")


class ReportsAnalyticsTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="report-owner",
            password="safe-password",
        )
        self.other_user = User.objects.create_user(
            username="report-other",
            password="safe-password",
        )
        self.today = timezone.localdate()
        self.recipe = Recipe.objects.create(
            title="Roasted vegetables",
            instructions="Roast until tender.",
        )
        self.second_recipe = Recipe.objects.create(
            title="Lentil soup",
            instructions="Simmer the lentils.",
        )

    def get_report(self, start_date=None, end_date=None):
        return self.client.get(
            reverse("reports_dashboard"),
            {
                "start_date": (start_date or self.today).isoformat(),
                "end_date": (end_date or self.today).isoformat(),
            },
        )

    def test_report_and_csv_require_login(self):
        for route in ("reports_dashboard", "reports_csv", "reports_pdf"):
            response = self.client.get(reverse(route))
            self.assertRedirects(
                response,
                f"{reverse('login')}?next={reverse(route)}",
            )

    def test_date_range_filters_meal_plans_and_validates_order(self):
        MealPlan.objects.create(
            user=self.user,
            recipe=self.recipe,
            date=self.today,
            meal_type="breakfast",
        )
        MealPlan.objects.create(
            user=self.user,
            recipe=self.second_recipe,
            date=self.today - timedelta(days=1),
            meal_type="lunch",
        )
        self.client.force_login(self.user)

        response = self.get_report()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["report_data"]["meal"]["total"], 1)

        invalid_response = self.get_report(
            start_date=self.today,
            end_date=self.today - timedelta(days=1),
        )
        self.assertEqual(invalid_response.status_code, 200)
        self.assertIsNone(invalid_response.context["report_data"])
        self.assertContains(invalid_response, "End date cannot be before start date.")

    def test_empty_report_returns_zero_summaries(self):
        self.client.force_login(self.user)

        response = self.get_report()

        self.assertEqual(response.status_code, 200)
        data = response.context["report_data"]
        self.assertEqual(data["meal"]["total"], 0)
        self.assertEqual(data["budget"]["total"], Decimal("0.00"))
        self.assertEqual(data["budget"]["usage_percentage"], Decimal("0.0"))
        self.assertEqual(data["pantry"]["total"], 0)
        self.assertEqual(data["leftover"]["total"], 0)
        self.assertEqual(data["grocery"]["item_count"], 0)

    def test_reports_calculate_metrics_and_isolate_user_data(self):
        for meal_type, recipe in (
            ("breakfast", self.recipe),
            ("lunch", self.recipe),
            ("dinner", self.second_recipe),
        ):
            MealPlan.objects.create(
                user=self.user,
                recipe=recipe,
                date=self.today,
                meal_type=meal_type,
                servings=2,
            )
        MealPlan.objects.create(
            user=self.other_user,
            recipe=self.second_recipe,
            date=self.today,
            meal_type="breakfast",
        )

        budget = Budget.objects.create(
            user=self.user,
            title="My monthly budget",
            month=self.today.month,
            year=self.today.year,
            total_amount=Decimal("50.00"),
        )
        BudgetExpense.objects.create(
            budget=budget,
            description="Market trip",
            amount=Decimal("20.00"),
            expense_date=self.today,
        )
        other_budget = Budget.objects.create(
            user=self.other_user,
            title="Private budget",
            month=self.today.month,
            year=self.today.year,
            total_amount=Decimal("900.00"),
        )
        BudgetExpense.objects.create(
            budget=other_budget,
            description="Private expense",
            amount=Decimal("800.00"),
            expense_date=self.today,
        )

        pantry = Pantry.objects.create(user=self.user)
        rice = Ingredient.objects.create(name="Report rice")
        eggs = Ingredient.objects.create(name="Report eggs")
        PantryItem.objects.create(
            pantry=pantry,
            ingredient=rice,
            quantity=Decimal("2.00"),
            unit="kg",
            expiry_date=self.today,
        )
        PantryItem.objects.create(
            pantry=pantry,
            ingredient=rice,
            quantity=Decimal("5.00"),
            unit="cups",
            expiry_date=self.today + timedelta(days=8),
        )
        PantryItem.objects.create(
            pantry=pantry,
            ingredient=eggs,
            quantity=Decimal("12.00"),
            unit="pieces",
        )
        other_pantry = Pantry.objects.create(user=self.other_user)
        PantryItem.objects.create(
            pantry=other_pantry,
            ingredient=eggs,
            quantity=Decimal("99.00"),
            unit="pieces",
            expiry_date=self.today,
        )

        Leftover.objects.create(
            user=self.user,
            food_name="Soup portion",
            quantity=Decimal("1.00"),
            unit="bowl",
            stored_date=self.today,
            use_by_date=self.today + timedelta(days=2),
            status="available",
        )
        Leftover.objects.create(
            user=self.user,
            food_name="Used-up rice",
            quantity=Decimal("1.00"),
            unit="cup",
            stored_date=self.today,
            status="consumed",
        )
        Leftover.objects.create(
            user=self.other_user,
            food_name="Private leftover",
            quantity=Decimal("1.00"),
            unit="box",
            stored_date=self.today,
        )

        grocery_list = GroceryList.objects.create(
            user=self.user,
            title="My groceries",
        )
        GroceryItem.objects.create(
            grocery_list=grocery_list,
            ingredient=rice,
            quantity=Decimal("1.00"),
            unit="kg",
            is_purchased=True,
        )
        GroceryItem.objects.create(
            grocery_list=grocery_list,
            ingredient=eggs,
            quantity=Decimal("6.00"),
            unit="pieces",
        )
        other_list = GroceryList.objects.create(
            user=self.other_user,
            title="Private groceries",
        )
        GroceryItem.objects.create(
            grocery_list=other_list,
            ingredient=eggs,
            quantity=Decimal("99.00"),
            unit="pieces",
            is_purchased=True,
        )

        self.client.force_login(self.user)
        response = self.get_report()

        self.assertEqual(response.status_code, 200)
        data = response.context["report_data"]
        self.assertEqual(data["meal"]["total"], 3)
        self.assertEqual(data["meal"]["type_summary"][0]["count"], 1)
        self.assertEqual(data["meal"]["most_used_recipes"][0]["recipe__title"], self.recipe.title)
        self.assertEqual(data["meal"]["most_used_recipes"][0]["plan_count"], 2)

        self.assertEqual(data["budget"]["total"], Decimal("50.00"))
        self.assertEqual(data["budget"]["expense_total"], Decimal("20.00"))
        self.assertEqual(data["budget"]["remaining_balance"], Decimal("30.00"))
        self.assertEqual(data["budget"]["usage_percentage"], Decimal("40.0"))
        self.assertFalse(data["budget"]["over_budget"])

        self.assertEqual(data["pantry"]["total"], 3)
        self.assertEqual(data["pantry"]["status_counts"]["expiring_today"], 1)
        self.assertEqual(data["pantry"]["status_counts"]["safe"], 1)
        self.assertEqual(data["pantry"]["status_counts"]["no_expiry_date"], 1)
        self.assertEqual(
            {(row["ingredient__name"], row["unit"]) for row in data["pantry"]["groups"]},
            {("Report rice", "kg"), ("Report rice", "cups"), ("Report eggs", "pieces")},
        )

        self.assertEqual(data["leftover"]["total"], 2)
        self.assertEqual(data["leftover"]["status_counts"]["available"], 1)
        self.assertEqual(data["leftover"]["status_counts"]["consumed"], 1)
        self.assertEqual(data["leftover"]["expiry_counts"]["expiring_soon"], 1)

        self.assertEqual(data["grocery"]["list_count"], 1)
        self.assertEqual(data["grocery"]["item_count"], 2)
        self.assertEqual(data["grocery"]["purchased_count"], 1)
        self.assertEqual(data["grocery"]["pending_count"], 1)
        self.assertEqual(data["grocery"]["completion_percentage"], Decimal("50.0"))

    def test_csv_export_filters_range_and_protects_formula_text(self):
        budget = Budget.objects.create(
            user=self.user,
            title="My monthly budget",
            month=self.today.month,
            year=self.today.year,
            total_amount=Decimal("100.00"),
        )
        BudgetExpense.objects.create(
            budget=budget,
            description="=SUM(1,1)",
            amount=Decimal("12.00"),
            expense_date=self.today,
        )
        BudgetExpense.objects.create(
            budget=budget,
            description="Outside selected range",
            amount=Decimal("3.00"),
            expense_date=self.today - timedelta(days=1),
        )
        self.client.force_login(self.user)

        response = self.client.get(
            reverse("reports_csv"),
            {
                "start_date": self.today.isoformat(),
                "end_date": self.today.isoformat(),
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "text/csv; charset=utf-8")
        csv_text = response.content.decode("utf-8")
        self.assertIn("'=SUM(1,1)", csv_text)
        self.assertNotIn("Outside selected range", csv_text)

    def test_csv_export_rejects_invalid_date_range(self):
        self.client.force_login(self.user)

        response = self.client.get(
            reverse("reports_csv"),
            {
                "start_date": self.today.isoformat(),
                "end_date": (self.today - timedelta(days=1)).isoformat(),
            },
        )

        self.assertEqual(response.status_code, 400)

    def test_pdf_export_generates_empty_report(self):
        self.client.force_login(self.user)

        response = self.client.get(
            reverse("reports_pdf"),
            {
                "start_date": self.today.isoformat(),
                "end_date": self.today.isoformat(),
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/pdf")
        self.assertTrue(response.content.startswith(b"%PDF-"))
        self.assertIn(self.today.isoformat(), response["Content-Disposition"])

    def test_pdf_export_uses_date_range_and_only_current_users_data(self):
        MealPlan.objects.create(
            user=self.user,
            recipe=self.recipe,
            date=self.today,
            meal_type="breakfast",
        )
        MealPlan.objects.create(
            user=self.user,
            recipe=self.second_recipe,
            date=self.today - timedelta(days=1),
            meal_type="lunch",
        )
        MealPlan.objects.create(
            user=self.other_user,
            recipe=self.second_recipe,
            date=self.today,
            meal_type="dinner",
        )
        self.client.force_login(self.user)

        with patch("core.views._build_reports_pdf", wraps=views._build_reports_pdf) as pdf_builder:
            response = self.client.get(
                reverse("reports_pdf"),
                {
                    "start_date": self.today.isoformat(),
                    "end_date": self.today.isoformat(),
                },
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/pdf")
        report_data = pdf_builder.call_args.args[0]
        self.assertEqual(report_data["start_date"], self.today)
        self.assertEqual(report_data["end_date"], self.today)
        self.assertEqual(report_data["meal"]["total"], 1)
        self.assertEqual(
            [plan.recipe.title for plan in report_data["meal"]["plans"]],
            [self.recipe.title],
        )

    def test_pdf_export_paginates_larger_reports(self):
        ingredient = Ingredient.objects.create(name="Bulk PDF ingredient")
        grocery_list = GroceryList.objects.create(
            user=self.user,
            title="Large report list",
        )
        GroceryItem.objects.bulk_create(
            [
                GroceryItem(
                    grocery_list=grocery_list,
                    ingredient=ingredient,
                    quantity=Decimal("1.00"),
                    unit="pieces",
                )
                for _ in range(120)
            ]
        )
        self.client.force_login(self.user)

        response = self.client.get(
            reverse("reports_pdf"),
            {
                "start_date": self.today.isoformat(),
                "end_date": self.today.isoformat(),
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.content.startswith(b"%PDF-"))
        page_count = len(re.findall(rb"/Type\s*/Page\b", response.content))
        self.assertGreater(page_count, 1)


class FamilyPreferencesTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="family-owner",
            password="safe-password",
        )
        self.other_user = User.objects.create_user(
            username="family-other",
            password="safe-password",
        )
        self.ingredient = Ingredient.objects.create(name="Family test peanuts")

    def create_member(self, user=None, name="Taylor"):
        profile, _ = UserProfile.objects.get_or_create(user=user or self.user)
        return FamilyMember.objects.create(
            profile=profile,
            name=name,
            age=32,
            relationship="Sibling",
        )

    def create_preference(self, member, kind="allergy", custom_text="Peanuts"):
        return FamilyFoodPreference.objects.create(
            family_member=member,
            preference_type=kind,
            custom_text=custom_text,
        )

    def test_all_family_pages_require_login(self):
        member = self.create_member()
        preference = self.create_preference(member)
        paths = (
            reverse("family_dashboard"),
            reverse("family_member_create"),
            reverse("family_member_detail", args=[member.pk]),
            reverse("family_member_edit", args=[member.pk]),
            reverse("family_member_delete", args=[member.pk]),
            reverse("family_preference_create", args=[member.pk]),
            reverse(
                "family_preference_edit",
                args=[member.pk, preference.pk],
            ),
            reverse(
                "family_preference_delete",
                args=[member.pk, preference.pk],
            ),
        )

        for path in paths:
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 302)
                self.assertTrue(response.url.startswith(reverse("login")))

    def test_family_member_and_preference_crud(self):
        other_profile, _ = UserProfile.objects.get_or_create(user=self.other_user)
        self.client.force_login(self.user)

        create_response = self.client.post(
            reverse("family_member_create"),
            {
                "name": "Taylor",
                "age": "32",
                "relationship": "Sibling",
                "profile": other_profile.pk,
            },
        )
        self.assertRedirects(
            create_response,
            reverse(
                "family_member_detail",
                args=[FamilyMember.objects.get(name="Taylor").pk],
            ),
        )
        member = FamilyMember.objects.get(name="Taylor")
        self.assertEqual(member.profile.user, self.user)

        dashboard_response = self.client.get(reverse("family_dashboard"))
        self.assertContains(dashboard_response, "Taylor")
        detail_response = self.client.get(
            reverse("family_member_detail", args=[member.pk])
        )
        self.assertEqual(detail_response.status_code, 200)

        edit_response = self.client.post(
            reverse("family_member_edit", args=[member.pk]),
            {"name": "Taylor Lee", "age": "33", "relationship": "Sibling"},
        )
        self.assertRedirects(
            edit_response,
            reverse("family_member_detail", args=[member.pk]),
        )
        member.refresh_from_db()
        self.assertEqual(member.name, "Taylor Lee")
        self.assertEqual(member.age, 33)

        ingredient_preference_response = self.client.post(
            reverse("family_preference_create", args=[member.pk]),
            {
                "preference_type": "allergy",
                "ingredient": self.ingredient.pk,
                "custom_text": "",
            },
        )
        self.assertRedirects(
            ingredient_preference_response,
            reverse("family_member_detail", args=[member.pk]),
        )
        preference = FamilyFoodPreference.objects.get(family_member=member)
        self.assertEqual(preference.ingredient, self.ingredient)
        self.assertEqual(preference.item_name, self.ingredient.name)

        custom_preference_response = self.client.post(
            reverse("family_preference_create", args=[member.pk]),
            {
                "preference_type": "dietary",
                "ingredient": "",
                "custom_text": "Vegetarian",
            },
        )
        self.assertRedirects(
            custom_preference_response,
            reverse("family_member_detail", args=[member.pk]),
        )
        custom_preference = FamilyFoodPreference.objects.get(
            family_member=member,
            preference_type="dietary",
        )
        self.assertEqual(custom_preference.item_name, "Vegetarian")

        preference_edit_response = self.client.post(
            reverse(
                "family_preference_edit",
                args=[member.pk, preference.pk],
            ),
            {
                "preference_type": "disliked_food",
                "ingredient": "",
                "custom_text": "Olives",
            },
        )
        self.assertRedirects(
            preference_edit_response,
            reverse("family_member_detail", args=[member.pk]),
        )
        preference.refresh_from_db()
        self.assertEqual(preference.preference_type, "disliked_food")
        self.assertEqual(preference.item_name, "Olives")

        confirm_preference = self.client.get(
            reverse(
                "family_preference_delete",
                args=[member.pk, custom_preference.pk],
            )
        )
        self.assertEqual(confirm_preference.status_code, 200)
        self.assertContains(confirm_preference, "Delete this dietary preference")
        delete_preference = self.client.post(
            reverse(
                "family_preference_delete",
                args=[member.pk, custom_preference.pk],
            )
        )
        self.assertRedirects(
            delete_preference,
            reverse("family_member_detail", args=[member.pk]),
        )
        self.assertFalse(
            FamilyFoodPreference.objects.filter(pk=custom_preference.pk).exists()
        )

        confirm_member = self.client.get(
            reverse("family_member_delete", args=[member.pk])
        )
        self.assertEqual(confirm_member.status_code, 200)
        delete_member = self.client.post(
            reverse("family_member_delete", args=[member.pk])
        )
        self.assertRedirects(delete_member, reverse("family_dashboard"))
        self.assertFalse(FamilyMember.objects.filter(pk=member.pk).exists())
        self.assertFalse(
            FamilyFoodPreference.objects.filter(pk=preference.pk).exists()
        )

    def test_invalid_member_and_preference_values_are_rejected(self):
        self.client.force_login(self.user)
        member_response = self.client.post(
            reverse("family_member_create"),
            {"name": "Invalid age", "age": "-1", "relationship": "Child"},
        )
        self.assertEqual(member_response.status_code, 200)
        self.assertContains(member_response, "Ensure this value is greater than or equal to 0.")
        self.assertFalse(FamilyMember.objects.filter(name="Invalid age").exists())

        member = self.create_member()
        empty_preference_response = self.client.post(
            reverse("family_preference_create", args=[member.pk]),
            {"preference_type": "allergy", "ingredient": "", "custom_text": ""},
        )
        self.assertEqual(empty_preference_response.status_code, 200)
        self.assertContains(
            empty_preference_response,
            "Choose an ingredient or enter a custom food or preference.",
        )
        both_preference_response = self.client.post(
            reverse("family_preference_create", args=[member.pk]),
            {
                "preference_type": "allergy",
                "ingredient": self.ingredient.pk,
                "custom_text": "Peanuts",
            },
        )
        self.assertEqual(both_preference_response.status_code, 200)
        self.assertContains(
            both_preference_response,
            "Choose an ingredient or enter custom text, not both.",
        )
        self.assertFalse(FamilyFoodPreference.objects.exists())

    def test_ingredient_used_by_family_preference_cannot_be_deleted(self):
        member = self.create_member()
        preference = FamilyFoodPreference.objects.create(
            family_member=member,
            preference_type="allergy",
            ingredient=self.ingredient,
        )

        with self.assertRaises(ProtectedError):
            self.ingredient.delete()

        self.assertTrue(Ingredient.objects.filter(pk=self.ingredient.pk).exists())
        preference.refresh_from_db()
        self.assertEqual(preference.ingredient_id, self.ingredient.pk)
        self.assertEqual(preference.item_name, self.ingredient.name)

    def test_family_members_and_preferences_are_user_scoped(self):
        own_member = self.create_member(name="My family member")
        other_member = self.create_member(
            user=self.other_user,
            name="Other user's member",
        )
        own_preference = self.create_preference(own_member)
        other_preference = self.create_preference(
            other_member,
            custom_text="Private restriction",
        )
        self.client.force_login(self.user)

        dashboard = self.client.get(reverse("family_dashboard"))
        self.assertContains(dashboard, "My family member")
        self.assertNotContains(dashboard, "Other user's member")

        for path in (
            reverse("family_member_detail", args=[other_member.pk]),
            reverse("family_member_edit", args=[other_member.pk]),
            reverse("family_member_delete", args=[other_member.pk]),
            reverse("family_preference_create", args=[other_member.pk]),
            reverse(
                "family_preference_edit",
                args=[other_member.pk, other_preference.pk],
            ),
            reverse(
                "family_preference_delete",
                args=[other_member.pk, other_preference.pk],
            ),
            reverse(
                "family_preference_edit",
                args=[own_member.pk, other_preference.pk],
            ),
            reverse(
                "family_preference_delete",
                args=[own_member.pk, other_preference.pk],
            ),
        ):
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 404)

        cross_user_edit = self.client.post(
            reverse("family_member_edit", args=[other_member.pk]),
            {"name": "Tampered", "age": "40", "relationship": "Friend"},
        )
        self.assertEqual(cross_user_edit.status_code, 404)
        cross_user_delete = self.client.post(
            reverse("family_preference_delete", args=[other_member.pk, other_preference.pk])
        )
        self.assertEqual(cross_user_delete.status_code, 404)

        member_preference_id_tamper = self.client.post(
            reverse(
                "family_preference_edit",
                args=[own_member.pk, own_preference.pk],
            ),
            {
                "preference_type": "restriction",
                "ingredient": "",
                "custom_text": "Changed",
                "family_member": other_member.pk,
            },
        )
        self.assertEqual(member_preference_id_tamper.status_code, 302)
        own_preference.refresh_from_db()
        self.assertEqual(own_preference.family_member, own_member)
        self.assertEqual(own_preference.item_name, "Changed")
        other_member.refresh_from_db()
        self.assertEqual(other_member.name, "Other user's member")

    def test_registration_creates_a_user_profile(self):
        response = self.client.post(
            reverse("register"),
            {
                "username": "new-family-user",
                "password1": "Strong-Password-987!",
                "password2": "Strong-Password-987!",
            },
        )

        self.assertEqual(response.status_code, 302)
        new_user = User.objects.get(username="new-family-user")
        self.assertTrue(UserProfile.objects.filter(user=new_user).exists())
        self.assertTrue(new_user.check_password("Strong-Password-987!"))
        self.assertNotEqual(new_user.password, "Strong-Password-987!")
        self.assertEqual(
            self.client.session.get("_auth_user_id"),
            str(new_user.pk),
        )
