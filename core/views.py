
import csv
from collections import Counter, defaultdict
from calendar import month_name
from decimal import Decimal
from datetime import timedelta
from html import escape
from io import BytesIO
import os

from django.contrib import messages
from django.contrib.auth import login, logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import UserCreationForm, AuthenticationForm
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Count, F, Prefetch, Q, Sum
from django.http import HttpResponse, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.views.decorators.http import require_GET, require_POST, require_http_methods

import reportlab
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import LongTable, Paragraph, SimpleDocTemplate, Spacer, TableStyle

from .forms import (
    BudgetExpenseForm,
    BudgetForm,
    BudgetPeriodForm,
    ExpenseFilterForm,
    FamilyFoodPreferenceForm,
    FamilyMemberForm,
    GroceryItemForm,
    GroceryListForm,
    GroceryPurchaseForm,
    LeftoverFilterForm,
    LeftoverForm,
    MealPlanForm,
    PantryItemForm,
    ProfileForm,
    PurchaseRecordForm,
    RecipeForm,
    RecipeIngredientFormSet,
    ReportDateRangeForm,
)
from .models import (
    Budget,
    BudgetExpense,
    FamilyFoodPreference,
    FamilyMember,
    GroceryItem,
    GroceryList,
    Ingredient,
    ExpiryAlert,
    Pantry,
    PantryItem,
    Purchase,
    PurchaseItem,
    Recipe,
    RecipeIngredient,
    MealPlan,
    GroceryItem,
    Leftover,
    UserProfile,
)

_REPORT_PDF_FONT_DIR = os.path.join(os.path.dirname(reportlab.__file__), "fonts")
pdfmetrics.registerFont(
    TTFont(
        "MealPlannerVera",
        os.path.join(_REPORT_PDF_FONT_DIR, "Vera.ttf"),
    )
)
pdfmetrics.registerFont(
    TTFont(
        "MealPlannerVera-Bold",
        os.path.join(_REPORT_PDF_FONT_DIR, "VeraBd.ttf"),
    )
)
pdfmetrics.registerFontFamily(
    "MealPlannerVera",
    normal="MealPlannerVera",
    bold="MealPlannerVera-Bold",
    italic="MealPlannerVera",
    boldItalic="MealPlannerVera-Bold",
)


def _budget_metrics(budget, user):
    expenses = BudgetExpense.objects.filter(
        budget__user=user,
        budget=budget,
    )
    total_spent = expenses.aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
    remaining_balance = budget.total_amount - total_spent
    usage_percentage = (
        (total_spent * Decimal("100") / budget.total_amount).quantize(Decimal("0.1"))
        if budget.total_amount
        else Decimal("0.0")
    )
    return {
        "total_budget": budget.total_amount,
        "total_spent": total_spent,
        "remaining_balance": remaining_balance,
        "usage_percentage": usage_percentage,
        "over_budget": total_spent > budget.total_amount,
        "over_budget_amount": (
            total_spent - budget.total_amount
            if total_spent > budget.total_amount
            else Decimal("0.00")
        ),
    }


def home_redirect(request):
    if request.user.is_authenticated:
        return redirect("dashboard")
    return redirect("login")


@login_required(login_url="login")
def dashboard(request):
    current_date = timezone.localdate()
    week_start = current_date - timedelta(days=current_date.weekday())
    week_end = week_start + timedelta(days=6)
    current_budget = None
    current_budget_metrics = None
    weekly_meals_by_date = defaultdict(list)
    if request.user.is_authenticated:
        weekly_meals = list(
            MealPlan.objects.filter(
                user=request.user,
                date__range=(week_start, week_end),
            ).select_related("recipe")
        )
        meal_type_order = {
            meal_type: index
            for index, (meal_type, _) in enumerate(MealPlan.MEAL_TYPES)
        }
        weekly_meals.sort(
            key=lambda meal: (
                meal.date,
                meal_type_order.get(meal.meal_type, len(meal_type_order)),
            )
        )
        for meal in weekly_meals:
            weekly_meals_by_date[meal.date].append(meal)

        grocery_summary = GroceryItem.objects.filter(
            grocery_list__user=request.user
        ).aggregate(
            total=Count("pk"),
            purchased=Count("pk", filter=Q(is_purchased=True)),
            pending=Count("pk", filter=Q(is_purchased=False)),
        )
    else:
        weekly_meals = []
        grocery_summary = {"total": 0, "purchased": 0, "pending": 0}

    if request.user.is_authenticated:
        current_budget = Budget.objects.filter(
            user=request.user,
            month=current_date.month,
            year=current_date.year,
        ).first()
        if current_budget:
            current_budget_metrics = _budget_metrics(current_budget, request.user)

    context = {
        "today": current_date,
        "total_recipes": Recipe.objects.count(),
        "total_meals": MealPlan.objects.filter(user=request.user).count()
        if request.user.is_authenticated
        else 0,
        "today_meals": [
            meal for meal in weekly_meals if meal.date == current_date
        ],
        "weekly_meal_overview": [
            {
                "date": week_start + timedelta(days=offset),
                "meals": weekly_meals_by_date[
                    week_start + timedelta(days=offset)
                ],
            }
            for offset in range(7)
        ],
        "total_pantry_items": PantryItem.objects.filter(pantry__user=request.user).count()
        if request.user.is_authenticated
        else 0,
        "total_grocery_items": grocery_summary["total"],
        "purchased_grocery_items": grocery_summary["purchased"],
        "pending_grocery_items": grocery_summary["pending"],
        "total_leftovers": Leftover.objects.filter(
            user=request.user,
            status="available",
        ).count()
        if request.user.is_authenticated
        else 0,
        "current_budget": current_budget,
        "current_budget_metrics": current_budget_metrics,
    }
    return render(request, "core/dashboard.html", context)


@login_required(login_url="login")
@require_GET
def budget_dashboard(request):
    today = timezone.localdate()
    period_form = BudgetPeriodForm(
        {
            "month": request.GET.get("month", str(today.month)),
            "year": request.GET.get("year", str(today.year)),
        }
    )
    if period_form.is_valid():
        selected_month = int(period_form.cleaned_data["month"])
        selected_year = period_form.cleaned_data["year"]
    else:
        selected_month = today.month
        selected_year = today.year

    budget = Budget.objects.filter(
        user=request.user,
        month=selected_month,
        year=selected_year,
    ).first()
    budget_metrics = None
    monthly_chart = []
    comparison_chart = []
    recent_expenses = []

    if budget:
        budget_metrics = _budget_metrics(budget, request.user)
        monthly_expenses = BudgetExpense.objects.filter(
            budget__user=request.user,
            budget=budget,
        )
        recent_expenses = list(
            monthly_expenses.order_by("-expense_date", "-created_at")[:5]
        )
        daily_totals = list(
            monthly_expenses.values("expense_date")
            .annotate(total=Sum("amount"))
            .order_by("expense_date")
        )
        highest_daily_total = max(
            (row["total"] for row in daily_totals),
            default=Decimal("0.00"),
        )
        for row in daily_totals:
            row["width_percent"] = (
                (row["total"] * Decimal("100") / highest_daily_total).quantize(
                    Decimal("1")
                )
                if highest_daily_total
                else Decimal("0")
            )
            row["label"] = row["expense_date"].strftime("%b %d")
        comparison_scale = max(
            budget_metrics["total_budget"],
            budget_metrics["total_spent"],
        )
        for label, amount in (
            ("Budget", budget_metrics["total_budget"]),
            ("Spent", budget_metrics["total_spent"]),
        ):
            comparison_chart.append(
                {
                    "label": label,
                    "amount": amount,
                    "width_percent": (
                        (amount * Decimal("100") / comparison_scale).quantize(
                            Decimal("1")
                        )
                        if comparison_scale
                        else Decimal("0")
                    ),
                }
            )
        monthly_chart = daily_totals

    yearly_budget_total = (
        Budget.objects.filter(user=request.user, year=selected_year).aggregate(
            total=Sum("total_amount")
        )["total"]
        or Decimal("0.00")
    )
    yearly_expense_total = (
        BudgetExpense.objects.filter(
            budget__user=request.user,
            budget__year=selected_year,
        ).aggregate(total=Sum("amount"))["total"]
        or Decimal("0.00")
    )

    return render(
        request,
        "core/budget_dashboard.html",
        {
            "period_form": period_form,
            "selected_month": selected_month,
            "selected_month_name": month_name[selected_month],
            "selected_year": selected_year,
            "budget": budget,
            "budget_metrics": budget_metrics,
            "monthly_chart": monthly_chart,
            "comparison_chart": comparison_chart,
            "recent_expenses": recent_expenses,
            "budgets": Budget.objects.filter(user=request.user).order_by(
                "-year",
                "-month",
                "title",
            ),
            "yearly_budget_total": yearly_budget_total,
            "yearly_expense_total": yearly_expense_total,
            "yearly_remaining_balance": yearly_budget_total - yearly_expense_total,
        },
    )


def _report_date_form(query):
    today = timezone.localdate()
    initial = {
        "start_date": today.replace(day=1).isoformat(),
        "end_date": today.isoformat(),
    }
    return ReportDateRangeForm(query or initial)


def _build_reports_data(user, start_date, end_date):
    today = timezone.localdate()

    meal_plans = list(
        MealPlan.objects.filter(
            user=user,
            date__range=(start_date, end_date),
        )
        .select_related("recipe")
        .order_by("date", "meal_type")
    )
    meal_type_counts = Counter(plan.meal_type for plan in meal_plans)
    meal_type_summary = [
        {
            "key": key,
            "label": label,
            "count": meal_type_counts.get(key, 0),
        }
        for key, label in MealPlan.MEAL_TYPES
    ]
    weekly_meals = defaultdict(int)
    monthly_meals = defaultdict(int)
    for plan in meal_plans:
        week_start = plan.date - timedelta(days=plan.date.weekday())
        weekly_meals[week_start] += 1
        monthly_meals[(plan.date.year, plan.date.month)] += 1
    weekly_summary = [
        {
            "start_date": week_start,
            "end_date": week_start + timedelta(days=6),
            "count": count,
        }
        for week_start, count in sorted(weekly_meals.items())
    ]
    monthly_summary = [
        {
            "label": f"{month_name[month]} {year}",
            "count": count,
        }
        for (year, month), count in sorted(monthly_meals.items())
    ]
    most_used_recipes = list(
        MealPlan.objects.filter(
            user=user,
            date__range=(start_date, end_date),
        )
        .values("recipe_id", "recipe__title")
        .annotate(plan_count=Count("id"))
        .order_by("-plan_count", "recipe__title")[:5]
    )

    budgets = Budget.objects.filter(user=user).filter(
        (
            Q(year__gt=start_date.year)
            | Q(year=start_date.year, month__gte=start_date.month)
        ),
        (
            Q(year__lt=end_date.year)
            | Q(year=end_date.year, month__lte=end_date.month)
        ),
    ).order_by("year", "month")
    budget_total = sum(
        (budget.total_amount for budget in budgets),
        Decimal("0.00"),
    )
    budget_expenses = list(
        BudgetExpense.objects.filter(
            budget__user=user,
            expense_date__range=(start_date, end_date),
        )
        .select_related("budget")
        .order_by("-expense_date", "-id")
    )
    expense_total = sum(
        (expense.amount for expense in budget_expenses),
        Decimal("0.00"),
    )
    remaining_balance = budget_total - expense_total
    usage_percentage = (
        (expense_total * Decimal("100") / budget_total).quantize(Decimal("0.1"))
        if budget_total
        else Decimal("0.0")
    )
    expense_by_date = list(
        BudgetExpense.objects.filter(
            budget__user=user,
            expense_date__range=(start_date, end_date),
        )
        .values("expense_date")
        .annotate(total=Sum("amount"))
        .order_by("expense_date")
    )
    highest_daily_expense = max(
        (row["total"] for row in expense_by_date),
        default=Decimal("0.00"),
    )
    for row in expense_by_date:
        row["width_percent"] = (
            (row["total"] * Decimal("100") / highest_daily_expense).quantize(
                Decimal("1")
            )
            if highest_daily_expense
            else Decimal("0")
        )
    budget_chart_scale = max(budget_total, expense_total)
    budget_comparison = [
        {
            "label": label,
            "amount": amount,
            "width_percent": (
                (amount * Decimal("100") / budget_chart_scale).quantize(
                    Decimal("1")
                )
                if budget_chart_scale
                else Decimal("0")
            ),
        }
        for label, amount in (("Budget", budget_total), ("Spent", expense_total))
    ]

    pantry_items = list(
        PantryItem.objects.filter(
            pantry__user=user,
            added_at__date__range=(start_date, end_date),
        )
        .select_related("ingredient")
        .order_by("ingredient__name", "unit", "expiry_date")
    )
    pantry_status_counts = {
        "expired": 0,
        "expiring_today": 0,
        "expiring_soon": 0,
        "safe": 0,
        "no_expiry_date": 0,
    }
    for item in pantry_items:
        (
            item.expiry_status_key,
            item.expiry_status,
            item.days_remaining,
        ) = _expiry_status(item.expiry_date, today)
        pantry_status_counts[item.expiry_status_key] += 1
    pantry_groups = list(
        PantryItem.objects.filter(
            pantry__user=user,
            added_at__date__range=(start_date, end_date),
        )
        .values("ingredient__name", "unit")
        .annotate(item_count=Count("id"), total_quantity=Sum("quantity"))
        .order_by("ingredient__name", "unit")
    )

    leftovers = list(
        Leftover.objects.filter(
            user=user,
            stored_date__range=(start_date, end_date),
        )
        .select_related("recipe")
        .order_by("use_by_date", "food_name")
    )
    leftover_status_counts = Counter(item.status for item in leftovers)
    leftover_expiry_counts = {
        "expired": 0,
        "expiring_today": 0,
        "expiring_soon": 0,
        "safe": 0,
        "no_expiry_date": 0,
    }
    for item in leftovers:
        item.expiry_status_key, item.expiry_status = _leftover_expiry_status(
            item.use_by_date,
            today,
        )
        if item.status == "available":
            leftover_expiry_counts[item.expiry_status_key.replace("-", "_")] += 1

    grocery_lists = GroceryList.objects.filter(
        user=user,
        created_at__date__range=(start_date, end_date),
    )
    grocery_items = list(
        GroceryItem.objects.filter(
            grocery_list__user=user,
            added_at__date__range=(start_date, end_date),
        )
        .select_related("grocery_list", "ingredient")
        .order_by("added_at", "ingredient__name")
    )
    purchased_count = sum(item.is_purchased for item in grocery_items)
    pending_count = len(grocery_items) - purchased_count
    grocery_completion = (
        (
            Decimal(purchased_count)
            * Decimal("100")
            / Decimal(len(grocery_items))
        ).quantize(Decimal("0.1"))
        if grocery_items
        else Decimal("0.0")
    )

    return {
        "start_date": start_date,
        "end_date": end_date,
        "meal": {
            "total": len(meal_plans),
            "type_summary": meal_type_summary,
            "most_used_recipes": most_used_recipes,
            "weekly_summary": weekly_summary,
            "monthly_summary": monthly_summary,
            "plans": meal_plans,
        },
        "budget": {
            "total": budget_total,
            "expense_total": expense_total,
            "remaining_balance": remaining_balance,
            "usage_percentage": usage_percentage,
            "over_budget": expense_total > budget_total,
            "expenses": budget_expenses,
            "expense_by_date": expense_by_date,
            "comparison": budget_comparison,
            "budgets": list(budgets),
        },
        "pantry": {
            "total": len(pantry_items),
            "status_counts": pantry_status_counts,
            "groups": pantry_groups,
            "items": pantry_items,
        },
        "leftover": {
            "total": len(leftovers),
            "status_counts": {
                "available": leftover_status_counts.get("available", 0),
                "consumed": leftover_status_counts.get("consumed", 0),
                "discarded": leftover_status_counts.get("discarded", 0),
            },
            "expiry_counts": leftover_expiry_counts,
            "items": leftovers,
        },
        "grocery": {
            "list_count": grocery_lists.count(),
            "item_count": len(grocery_items),
            "purchased_count": purchased_count,
            "pending_count": pending_count,
            "completion_percentage": grocery_completion,
            "items": grocery_items,
        },
    }


@login_required(login_url="login")
@require_GET
def reports_dashboard(request):
    form = _report_date_form(request.GET)
    report_data = None
    if form.is_valid():
        report_data = _build_reports_data(
            request.user,
            form.cleaned_data["start_date"],
            form.cleaned_data["end_date"],
        )
    return render(
        request,
        "core/reports_dashboard.html",
        {"date_form": form, "report_data": report_data},
    )


def _safe_csv_cell(value):
    if not isinstance(value, str):
        return value
    first_character = value.lstrip(" \t\r\n")[:1]
    if first_character in ("=", "+", "-", "@"):
        return "'" + value
    return value


@login_required(login_url="login")
@require_GET
def reports_csv(request):
    form = _report_date_form(request.GET)
    if not form.is_valid():
        return HttpResponseBadRequest("Please provide a valid report date range.")

    report_data = _build_reports_data(
        request.user,
        form.cleaned_data["start_date"],
        form.cleaned_data["end_date"],
    )
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = (
        f'attachment; filename="reports_{report_data["start_date"]}_'
        f'{report_data["end_date"]}.csv"'
    )
    writer = csv.writer(response)
    writer.writerow(
        ("Section", "Date", "Name", "Details", "Quantity", "Unit", "Amount", "Status")
    )

    def write_row(*values):
        writer.writerow(_safe_csv_cell(value) for value in values)

    write_row(
        "Summary",
        "",
        "Date range",
        f'{report_data["start_date"].isoformat()} to '
        f'{report_data["end_date"].isoformat()}',
        "",
        "",
        "",
        "",
    )
    write_row(
        "Summary",
        "",
        "Meals planned",
        report_data["meal"]["total"],
        "",
        "",
        "",
        "",
    )
    for row in report_data["meal"]["type_summary"]:
        write_row("Meal type", "", row["label"], row["count"], "", "", "", "")
    for row in report_data["meal"]["most_used_recipes"]:
        write_row(
            "Most-used recipe",
            "",
            row["recipe__title"],
            f'{row["plan_count"]} planned meal(s)',
            "",
            "",
            "",
            "",
        )
    for row in report_data["meal"]["weekly_summary"]:
        write_row(
            "Weekly meal summary",
            row["start_date"].isoformat(),
            "Meals planned",
            row["count"],
            "",
            "",
            "",
            "",
        )
    for row in report_data["meal"]["monthly_summary"]:
        write_row(
            "Monthly meal summary",
            "",
            row["label"],
            row["count"],
            "",
            "",
            "",
            "",
        )
    write_row(
        "Budget summary",
        "",
        "Budget allocation for months overlapping range",
        "",
        "",
        "",
        report_data["budget"]["total"],
        "",
    )
    write_row(
        "Budget summary",
        "",
        "Expenses in selected date range",
        "",
        "",
        "",
        report_data["budget"]["expense_total"],
        "",
    )
    write_row(
        "Budget summary",
        "",
        "Remaining balance",
        f'{report_data["budget"]["usage_percentage"]}% used',
        "",
        "",
        report_data["budget"]["remaining_balance"],
        "Over budget" if report_data["budget"]["over_budget"] else "Within budget",
    )
    for key, count in report_data["pantry"]["status_counts"].items():
        write_row("Pantry expiry summary", "", key, count, "", "", "", "")
    for row in report_data["pantry"]["groups"]:
        write_row(
            "Pantry ingredient summary",
            "",
            row["ingredient__name"],
            f'{row["item_count"]} record(s)',
            row["total_quantity"],
            row["unit"],
            "",
            "",
        )
    for key, count in report_data["leftover"]["status_counts"].items():
        write_row("Leftover summary", "", key, count, "", "", "", "")
    for key, count in report_data["leftover"]["expiry_counts"].items():
        write_row("Available leftover expiry summary", "", key, count, "", "", "", "")
    write_row(
        "Grocery summary",
        "",
        "Lists created in range",
        report_data["grocery"]["list_count"],
        "",
        "",
        "",
        "",
    )
    write_row(
        "Grocery summary",
        "",
        "Items added in range",
        report_data["grocery"]["item_count"],
        "",
        "",
        "",
        "",
    )
    write_row(
        "Grocery summary",
        "",
        "Purchase completion",
        f'{report_data["grocery"]["completion_percentage"]}%',
        "",
        "",
        "",
        "",
    )

    for plan in report_data["meal"]["plans"]:
        write_row(
            "Meal plan",
            plan.date.isoformat(),
            plan.recipe.title,
            f"{plan.get_meal_type_display()}; {plan.servings} serving(s)",
            plan.servings,
            "",
            "",
            "",
        )
    for expense in report_data["budget"]["expenses"]:
        write_row(
            "Budget expense",
            expense.expense_date.isoformat(),
            expense.description,
            expense.budget.title,
            "",
            "",
            expense.amount,
            "",
        )
    for item in report_data["pantry"]["items"]:
        write_row(
            "Pantry item",
            timezone.localdate(item.added_at).isoformat(),
            item.ingredient.name,
            f"Expiry: {item.expiry_date.isoformat() if item.expiry_date else 'None'}",
            item.quantity,
            item.unit,
            "",
            item.expiry_status,
        )
    for item in report_data["leftover"]["items"]:
        write_row(
            "Leftover",
            item.stored_date.isoformat(),
            item.food_name,
            item.notes,
            item.quantity,
            item.unit,
            "",
            f"{item.get_status_display()}; {item.expiry_status}",
        )
    for item in report_data["grocery"]["items"]:
        write_row(
            "Grocery item",
            timezone.localdate(item.added_at).isoformat(),
            item.ingredient.name,
            item.grocery_list.title,
            item.quantity,
            item.unit,
            "",
            "Purchased" if item.is_purchased else "Pending",
        )
    return response


def _build_reports_pdf(report_data):
    buffer = BytesIO()
    generated_date = timezone.localdate()
    document = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        rightMargin=15 * mm,
        leftMargin=15 * mm,
        topMargin=22 * mm,
        bottomMargin=18 * mm,
        title="404 Hunger Not Found Reports",
        author="404 Hunger Not Found",
    )
    styles = {
        "title": ParagraphStyle(
            "ReportTitle",
            fontName="MealPlannerVera-Bold",
            fontSize=20,
            leading=25,
            textColor=colors.HexColor("#244a35"),
            spaceAfter=5,
        ),
        "subtitle": ParagraphStyle(
            "ReportSubtitle",
            fontName="MealPlannerVera",
            fontSize=9,
            leading=13,
            textColor=colors.HexColor("#596a60"),
            spaceAfter=3,
        ),
        "section": ParagraphStyle(
            "ReportSection",
            fontName="MealPlannerVera-Bold",
            fontSize=13,
            leading=17,
            textColor=colors.HexColor("#244a35"),
            spaceBefore=11,
            spaceAfter=7,
            keepWithNext=True,
        ),
        "body": ParagraphStyle(
            "ReportBody",
            fontName="MealPlannerVera",
            fontSize=8,
            leading=10,
            textColor=colors.HexColor("#304238"),
            splitLongWords=True,
        ),
        "table_header": ParagraphStyle(
            "ReportTableHeader",
            fontName="MealPlannerVera-Bold",
            fontSize=8,
            leading=10,
            textColor=colors.white,
        ),
    }
    story = [
        Paragraph("404 Hunger Not Found", styles["subtitle"]),
        Paragraph("Reports &amp; Analytics", styles["title"]),
        Paragraph(
            f'Report generated {generated_date.strftime("%B %d, %Y")}',
            styles["subtitle"],
        ),
        Paragraph(
            f'Selected period: {report_data["start_date"].strftime("%B %d, %Y")} '
            f'to {report_data["end_date"].strftime("%B %d, %Y")}',
            styles["subtitle"],
        ),
        Spacer(1, 5 * mm),
    ]

    def add_table(title, headers, rows, column_fractions):
        story.append(Paragraph(escape(title), styles["section"]))
        no_records = not rows
        if no_records:
            rows = [("No records for this date range.",) + ("",) * (len(headers) - 1)]
        table_data = [
            [
                Paragraph(escape(str(value)), styles["table_header"])
                for value in headers
            ]
        ]
        table_data.extend(
            [
                [
                    Paragraph(
                        escape("Not specified" if value is None else str(value))
                        .replace("\n", "<br/>"),
                        styles["body"],
                    )
                    for value in row
                ]
                for row in rows
            ]
        )
        table = LongTable(
            table_data,
            colWidths=[document.width * fraction for fraction in column_fractions],
            repeatRows=1,
            splitByRow=1,
            hAlign="LEFT",
        )
        table_style = [
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#286046")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#dce6de")),
            ("LEFTPADDING", (0, 0), (-1, -1), 6),
            ("RIGHTPADDING", (0, 0), (-1, -1), 6),
            ("TOPPADDING", (0, 0), (-1, -1), 5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
            (
                "ROWBACKGROUNDS",
                (0, 1),
                (-1, -1),
                (colors.white, colors.HexColor("#f5f8f5")),
            ),
        ]
        if no_records:
            table_style.append(("SPAN", (0, 1), (-1, 1)))
        table.setStyle(TableStyle(table_style))
        story.extend((table, Spacer(1, 3 * mm)))

    meal_summary_rows = [
        ("Total planned meals", report_data["meal"]["total"]),
    ]
    meal_summary_rows.extend(
        (row["label"], row["count"])
        for row in report_data["meal"]["type_summary"]
    )
    add_table("Meal Planning Summary", ("Metric", "Count"), meal_summary_rows, (0.72, 0.28))
    add_table(
        "Most-used Recipes",
        ("Recipe", "Planned meals"),
        [
            (row["recipe__title"], row["plan_count"])
            for row in report_data["meal"]["most_used_recipes"]
        ],
        (0.72, 0.28),
    )
    add_table(
        "Weekly Meal Summary",
        ("Week starting", "Week ending", "Planned meals"),
        [
            (
                row["start_date"].isoformat(),
                row["end_date"].isoformat(),
                row["count"],
            )
            for row in report_data["meal"]["weekly_summary"]
        ],
        (0.36, 0.36, 0.28),
    )
    add_table(
        "Monthly Meal Summary",
        ("Month", "Planned meals"),
        [
            (row["label"], row["count"])
            for row in report_data["meal"]["monthly_summary"]
        ],
        (0.72, 0.28),
    )
    add_table(
        "Planned Meal Details",
        ("Date", "Recipe", "Meal", "Servings"),
        [
            (
                plan.date.isoformat(),
                plan.recipe.title,
                plan.get_meal_type_display(),
                plan.servings,
            )
            for plan in report_data["meal"]["plans"]
        ],
        (0.18, 0.45, 0.19, 0.18),
    )

    add_table(
        "Budget & Expenses Summary",
        ("Metric", "Amount / status"),
        (
            ("Budget allocation for months overlapping range", report_data["budget"]["total"]),
            ("Expenses recorded in selected range", report_data["budget"]["expense_total"]),
            ("Remaining balance", report_data["budget"]["remaining_balance"]),
            ("Budget usage", f'{report_data["budget"]["usage_percentage"]}%'),
            (
                "Status",
                "Over budget" if report_data["budget"]["over_budget"] else "Within budget",
            ),
        ),
        (0.72, 0.28),
    )
    add_table(
        "Budget Expense Details",
        ("Date", "Description", "Budget", "Amount"),
        [
            (
                expense.expense_date.isoformat(),
                expense.description,
                expense.budget.title,
                expense.amount,
            )
            for expense in report_data["budget"]["expenses"]
        ],
        (0.17, 0.43, 0.24, 0.16),
    )

    add_table(
        "Pantry & Expiry Summary",
        ("Expiry status", "Records"),
        [
            (label, report_data["pantry"]["status_counts"][key])
            for key, label in (
                ("expired", "Expired"),
                ("expiring_today", "Expiring Today"),
                ("expiring_soon", "Expiring Soon"),
                ("safe", "Safe"),
                ("no_expiry_date", "No Expiry Date"),
            )
        ],
        (0.72, 0.28),
    )
    add_table(
        "Pantry Inventory by Ingredient and Unit",
        ("Ingredient", "Unit", "Records", "Total quantity"),
        [
            (
                row["ingredient__name"],
                row["unit"],
                row["item_count"],
                row["total_quantity"],
            )
            for row in report_data["pantry"]["groups"]
        ],
        (0.40, 0.18, 0.18, 0.24),
    )
    add_table(
        "Pantry Item Details",
        ("Ingredient", "Quantity", "Expiry date", "Status"),
        [
            (
                item.ingredient.name,
                f"{item.quantity} {item.unit}",
                item.expiry_date.isoformat() if item.expiry_date else "No expiry date",
                item.expiry_status,
            )
            for item in report_data["pantry"]["items"]
        ],
        (0.34, 0.2, 0.23, 0.23),
    )

    add_table(
        "Leftover Summary",
        ("Metric", "Count"),
        [
            ("Total", report_data["leftover"]["total"]),
            ("Available", report_data["leftover"]["status_counts"]["available"]),
            ("Consumed", report_data["leftover"]["status_counts"]["consumed"]),
            ("Discarded", report_data["leftover"]["status_counts"]["discarded"]),
            ("Available and expired", report_data["leftover"]["expiry_counts"]["expired"]),
            (
                "Available and expiring today",
                report_data["leftover"]["expiry_counts"]["expiring_today"],
            ),
            (
                "Available and expiring soon",
                report_data["leftover"]["expiry_counts"]["expiring_soon"],
            ),
        ],
        (0.72, 0.28),
    )
    add_table(
        "Leftover Details",
        ("Food", "Quantity", "Stored", "Use by", "Status / expiry"),
        [
            (
                item.food_name,
                f"{item.quantity} {item.unit}",
                item.stored_date.isoformat(),
                item.use_by_date.isoformat() if item.use_by_date else "No expiry date",
                f"{item.get_status_display()} / {item.expiry_status}",
            )
            for item in report_data["leftover"]["items"]
        ],
        (0.28, 0.16, 0.17, 0.17, 0.22),
    )

    add_table(
        "Grocery Activity Summary",
        ("Metric", "Count / percentage"),
        (
            ("Lists created in range", report_data["grocery"]["list_count"]),
            ("Items added in range", report_data["grocery"]["item_count"]),
            ("Currently purchased", report_data["grocery"]["purchased_count"]),
            ("Currently pending", report_data["grocery"]["pending_count"]),
            ("Purchase completion", f'{report_data["grocery"]["completion_percentage"]}%'),
        ),
        (0.72, 0.28),
    )
    add_table(
        "Grocery Item Details",
        ("List", "Item", "Quantity", "Added", "Current status"),
        [
            (
                item.grocery_list.title,
                item.ingredient.name,
                f"{item.quantity} {item.unit}",
                timezone.localdate(item.added_at).isoformat(),
                "Purchased" if item.is_purchased else "Pending",
            )
            for item in report_data["grocery"]["items"]
        ],
        (0.25, 0.25, 0.18, 0.16, 0.16),
    )
    story.append(
        Paragraph(
            "Grocery activity reflects current purchase status; grocery items do not store a purchase timestamp or price.",
            styles["subtitle"],
        )
    )

    def draw_page(canvas, doc):
        canvas.saveState()
        canvas.setStrokeColor(colors.HexColor("#dce6de"))
        canvas.line(doc.leftMargin, A4[1] - 15 * mm, A4[0] - doc.rightMargin, A4[1] - 15 * mm)
        canvas.setFont("MealPlannerVera", 7)
        canvas.setFillColor(colors.HexColor("#65766b"))
        canvas.drawString(
            doc.leftMargin,
            A4[1] - 11 * mm,
            "404 Hunger Not Found | Reports",
        )
        canvas.line(doc.leftMargin, 13 * mm, A4[0] - doc.rightMargin, 13 * mm)
        canvas.drawString(doc.leftMargin, 8 * mm, "Private user report")
        canvas.drawRightString(A4[0] - doc.rightMargin, 8 * mm, f"Page {doc.page}")
        canvas.restoreState()

    document.build(story, onFirstPage=draw_page, onLaterPages=draw_page)
    return buffer.getvalue()


@login_required(login_url="login")
@require_GET
def reports_pdf(request):
    form = _report_date_form(request.GET)
    if not form.is_valid():
        return HttpResponseBadRequest("Please provide a valid report date range.")

    report_data = _build_reports_data(
        request.user,
        form.cleaned_data["start_date"],
        form.cleaned_data["end_date"],
    )
    response = HttpResponse(
        _build_reports_pdf(report_data),
        content_type="application/pdf",
    )
    response["Content-Disposition"] = (
        f'attachment; filename="reports_{report_data["start_date"]}_'
        f'{report_data["end_date"]}.pdf"'
    )
    return response


@login_required(login_url="login")
@require_http_methods(["GET", "POST"])
def budget_create(request):
    form_data = request.POST if request.method == "POST" else None
    initial = None
    if request.method == "GET":
        today = timezone.localdate()
        initial = {
            "month": request.GET.get("month", today.month),
            "year": request.GET.get("year", today.year),
        }
    form = BudgetForm(form_data, initial=initial, user=request.user)
    if request.method == "POST":
        if form.is_valid():
            try:
                with transaction.atomic():
                    budget = form.save(commit=False)
                    budget.user = request.user
                    budget.save()
            except IntegrityError:
                form.add_error("month", "A budget already exists for this month and year.")
                messages.error(request, "A budget already exists for that period.")
            else:
                messages.success(request, "Monthly budget created.")
                return redirect("budget_detail", pk=budget.pk)
        else:
            messages.error(request, "Please correct the highlighted errors and try again.")

    return render(
        request,
        "core/budget_form.html",
        {
            "form": form,
            "page_heading": "Create monthly budget",
            "submit_label": "Create budget",
        },
    )


@login_required(login_url="login")
@require_GET
def budget_detail(request, pk):
    budget = get_object_or_404(
        Budget.objects.filter(user=request.user),
        pk=pk,
    )
    metrics = _budget_metrics(budget, request.user)
    filter_form = ExpenseFilterForm(request.GET)
    expenses = BudgetExpense.objects.filter(
        budget__user=request.user,
        budget=budget,
    )
    if filter_form.is_valid():
        search = filter_form.cleaned_data["search"]
        expense_date = filter_form.cleaned_data["expense_date"]
        if search:
            expenses = expenses.filter(description__icontains=search)
        if expense_date:
            expenses = expenses.filter(expense_date=expense_date)

    return render(
        request,
        "core/budget_detail.html",
        {
            "budget": budget,
            "metrics": metrics,
            "expenses": expenses.order_by("-expense_date", "-created_at"),
            "filter_form": filter_form,
            "has_filters": bool(
                request.GET.get("search") or request.GET.get("expense_date")
            ),
        },
    )


@login_required(login_url="login")
@require_http_methods(["GET", "POST"])
def budget_edit(request, pk):
    budget = get_object_or_404(Budget.objects.filter(user=request.user), pk=pk)
    form_data = request.POST if request.method == "POST" else None
    form = BudgetForm(form_data, instance=budget, user=request.user)
    if request.method == "POST":
        if form.is_valid():
            try:
                with transaction.atomic():
                    budget = form.save(commit=False)
                    budget.user = request.user
                    budget.save()
            except IntegrityError:
                form.add_error("month", "A budget already exists for this month and year.")
                messages.error(request, "A budget already exists for that period.")
            else:
                messages.success(request, "Budget updated.")
                return redirect("budget_detail", pk=budget.pk)
        else:
            messages.error(request, "Please correct the highlighted errors and try again.")

    return render(
        request,
        "core/budget_form.html",
        {
            "form": form,
            "page_heading": "Edit budget",
            "submit_label": "Save changes",
            "budget": budget,
        },
    )


@login_required(login_url="login")
@require_http_methods(["GET", "POST"])
def budget_delete(request, pk):
    budget = get_object_or_404(Budget.objects.filter(user=request.user), pk=pk)
    if request.method == "POST":
        budget.delete()
        messages.success(request, "Budget and its expenses deleted.")
        return redirect("budget_dashboard")
    return render(
        request,
        "core/budget_confirm_delete.html",
        {"budget": budget},
    )


@login_required(login_url="login")
@require_http_methods(["GET", "POST"])
def budget_expense_create(request, budget_id):
    budget = get_object_or_404(Budget.objects.filter(user=request.user), pk=budget_id)
    form_data = request.POST if request.method == "POST" else None
    form = BudgetExpenseForm(form_data, budget=budget)
    if request.method == "POST":
        if form.is_valid():
            expense = form.save(commit=False)
            expense.budget = budget
            expense.save()
            messages.success(request, "Expense added.")
            return redirect("budget_detail", pk=budget.pk)
        messages.error(request, "Please correct the highlighted errors and try again.")

    return render(
        request,
        "core/budget_expense_form.html",
        {
            "form": form,
            "budget": budget,
            "page_heading": "Add expense",
            "submit_label": "Add expense",
        },
    )


@login_required(login_url="login")
@require_http_methods(["GET", "POST"])
def budget_expense_edit(request, budget_id, expense_id):
    budget = get_object_or_404(Budget.objects.filter(user=request.user), pk=budget_id)
    expense = get_object_or_404(
        BudgetExpense.objects.filter(budget__user=request.user, budget=budget),
        pk=expense_id,
    )
    form_data = request.POST if request.method == "POST" else None
    form = BudgetExpenseForm(form_data, instance=expense, budget=budget)
    if request.method == "POST":
        if form.is_valid():
            expense = form.save(commit=False)
            expense.budget = budget
            expense.save()
            messages.success(request, "Expense updated.")
            return redirect("budget_detail", pk=budget.pk)
        messages.error(request, "Please correct the highlighted errors and try again.")

    return render(
        request,
        "core/budget_expense_form.html",
        {
            "form": form,
            "budget": budget,
            "expense": expense,
            "page_heading": "Edit expense",
            "submit_label": "Save changes",
        },
    )


@login_required(login_url="login")
@require_http_methods(["GET", "POST"])
def budget_expense_delete(request, budget_id, expense_id):
    budget = get_object_or_404(Budget.objects.filter(user=request.user), pk=budget_id)
    expense = get_object_or_404(
        BudgetExpense.objects.filter(budget__user=request.user, budget=budget),
        pk=expense_id,
    )
    if request.method == "POST":
        expense.delete()
        messages.success(request, "Expense deleted.")
        return redirect("budget_detail", pk=budget.pk)
    return render(
        request,
        "core/budget_expense_confirm_delete.html",
        {"budget": budget, "expense": expense},
    )


def _get_user_profile(user):
    profile, _ = UserProfile.objects.get_or_create(user=user)
    return profile


@login_required(login_url="login")
@require_http_methods(["GET", "POST"])
def profile_view(request):
    profile = _get_user_profile(request.user)
    form = ProfileForm(
        request.POST if request.method == "POST" else None,
        user=request.user,
        profile=profile,
    )

    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            form.save()
        messages.success(request, "Profile updated.")
        return redirect("profile")

    return render(request, "core/profile.html", {"form": form})


def _get_owned_family_member(request, member_id):
    return get_object_or_404(
        FamilyMember.objects.select_related("profile"),
        pk=member_id,
        profile__user=request.user,
    )


@login_required(login_url="login")
@require_GET
def family_dashboard(request):
    profile = _get_user_profile(request.user)
    family_members = (
        FamilyMember.objects.filter(profile=profile)
        .prefetch_related(
            Prefetch(
                "preferences",
                queryset=FamilyFoodPreference.objects.select_related("ingredient"),
            )
        )
    )
    return render(
        request,
        "core/family_dashboard.html",
        {"family_members": family_members},
    )


@login_required(login_url="login")
@require_http_methods(["GET", "POST"])
def family_member_create(request):
    form_data = request.POST if request.method == "POST" else None
    form = FamilyMemberForm(form_data)
    if request.method == "POST" and form.is_valid():
        family_member = form.save(commit=False)
        family_member.profile = _get_user_profile(request.user)
        family_member.save()
        messages.success(request, "Family member added.")
        return redirect("family_member_detail", member_id=family_member.pk)
    return render(
        request,
        "core/family_member_form.html",
        {
            "form": form,
            "page_heading": "Add family member",
            "submit_label": "Add family member",
        },
    )


@login_required(login_url="login")
@require_GET
def family_member_detail(request, member_id):
    family_member = get_object_or_404(
        FamilyMember.objects.prefetch_related(
            Prefetch(
                "preferences",
                queryset=FamilyFoodPreference.objects.select_related("ingredient"),
            )
        ),
        pk=member_id,
        profile__user=request.user,
    )
    return render(
        request,
        "core/family_member_detail.html",
        {"family_member": family_member},
    )


@login_required(login_url="login")
@require_http_methods(["GET", "POST"])
def family_member_edit(request, member_id):
    family_member = _get_owned_family_member(request, member_id)
    form = FamilyMemberForm(
        request.POST if request.method == "POST" else None,
        instance=family_member,
    )
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Family member updated.")
        return redirect("family_member_detail", member_id=family_member.pk)
    return render(
        request,
        "core/family_member_form.html",
        {
            "form": form,
            "family_member": family_member,
            "page_heading": "Edit family member",
            "submit_label": "Save changes",
        },
    )


@login_required(login_url="login")
@require_http_methods(["GET", "POST"])
def family_member_delete(request, member_id):
    family_member = _get_owned_family_member(request, member_id)
    if request.method == "POST":
        family_member.delete()
        messages.success(request, "Family member and preferences deleted.")
        return redirect("family_dashboard")
    return render(
        request,
        "core/family_member_confirm_delete.html",
        {"family_member": family_member},
    )


@login_required(login_url="login")
@require_http_methods(["GET", "POST"])
def family_preference_create(request, member_id):
    family_member = _get_owned_family_member(request, member_id)
    form_data = request.POST if request.method == "POST" else None
    form = FamilyFoodPreferenceForm(form_data)
    if request.method == "POST" and form.is_valid():
        preference = form.save(commit=False)
        preference.family_member = family_member
        preference.save()
        messages.success(request, "Food preference added.")
        return redirect("family_member_detail", member_id=family_member.pk)
    return render(
        request,
        "core/family_preference_form.html",
        {
            "form": form,
            "family_member": family_member,
            "page_heading": "Add food preference",
            "submit_label": "Add preference",
        },
    )


@login_required(login_url="login")
@require_http_methods(["GET", "POST"])
def family_preference_edit(request, member_id, preference_id):
    family_member = _get_owned_family_member(request, member_id)
    preference = get_object_or_404(
        FamilyFoodPreference,
        pk=preference_id,
        family_member=family_member,
    )
    form = FamilyFoodPreferenceForm(
        request.POST if request.method == "POST" else None,
        instance=preference,
    )
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Food preference updated.")
        return redirect("family_member_detail", member_id=family_member.pk)
    return render(
        request,
        "core/family_preference_form.html",
        {
            "form": form,
            "family_member": family_member,
            "preference": preference,
            "page_heading": "Edit food preference",
            "submit_label": "Save changes",
        },
    )


@login_required(login_url="login")
@require_http_methods(["GET", "POST"])
def family_preference_delete(request, member_id, preference_id):
    family_member = _get_owned_family_member(request, member_id)
    preference = get_object_or_404(
        FamilyFoodPreference,
        pk=preference_id,
        family_member=family_member,
    )
    if request.method == "POST":
        preference.delete()
        messages.success(request, "Food preference deleted.")
        return redirect("family_member_detail", member_id=family_member.pk)
    return render(
        request,
        "core/family_preference_confirm_delete.html",
        {"family_member": family_member, "preference": preference},
    )


def register_view(request):
    if request.method == "POST":
        form = UserCreationForm(request.POST)

        if form.is_valid():
            user = form.save()
            UserProfile.objects.get_or_create(user=user)
            login(request, user)
            return redirect("dashboard")
    else:
        form = UserCreationForm()

    return render(request, "core/register.html", {"form": form})


def login_view(request):
    if request.method == "POST":
        form = AuthenticationForm(request, data=request.POST)

        if form.is_valid():
            user = form.get_user()
            login(request, user)
            return redirect("dashboard")
    else:
        form = AuthenticationForm()

    return render(request, "core/login.html", {"form": form})


@require_POST
def logout_view(request):
    logout(request)
    return redirect("login")


def _require_recipe_permission(request, permission):
    if not request.user.has_perm(f"core.{permission}_recipe"):
        raise PermissionDenied


def recipe_list(request):
    search_query = request.GET.get("q", "").strip()
    recipes = Recipe.objects.all()
    if search_query:
        recipes = recipes.filter(title__icontains=search_query)

    return render(
        request,
        "core/recipe_list.html",
        {"recipes": recipes.order_by("-created_at"), "search_query": search_query},
    )


def recipe_detail(request, pk):
    recipe = get_object_or_404(
        Recipe.objects.prefetch_related(
            Prefetch(
                "recipe_ingredients",
                queryset=RecipeIngredient.objects.select_related("ingredient"),
            )
        ),
        pk=pk,
    )
    return render(request, "core/recipe_detail.html", {"recipe": recipe})


@login_required(login_url="login")
@require_http_methods(["GET", "POST"])
def recipe_create(request):
    _require_recipe_permission(request, "add")
    recipe = Recipe()
    form_data = request.POST if request.method == "POST" else None
    form = RecipeForm(form_data, instance=recipe)
    ingredient_formset = RecipeIngredientFormSet(
        form_data,
        instance=recipe,
        prefix="ingredients",
    )

    if request.method == "POST":
        recipe_is_valid = form.is_valid()
        ingredients_are_valid = ingredient_formset.is_valid()
        if recipe_is_valid and ingredients_are_valid:
            with transaction.atomic():
                recipe = form.save()
                ingredient_formset.instance = recipe
                ingredient_formset.save()
            return redirect("recipe_detail", pk=recipe.pk)

    return render(
        request,
        "core/recipe_form.html",
        {
            "form": form,
            "ingredient_formset": ingredient_formset,
            "page_heading": "Add a recipe",
            "submit_label": "Save recipe",
        },
    )


@login_required(login_url="login")
@require_http_methods(["GET", "POST"])
def recipe_edit(request, pk):
    _require_recipe_permission(request, "change")
    recipe = get_object_or_404(Recipe, pk=pk)
    form_data = request.POST if request.method == "POST" else None
    form = RecipeForm(form_data, instance=recipe)
    ingredient_formset = RecipeIngredientFormSet(
        form_data,
        instance=recipe,
        prefix="ingredients",
    )

    if request.method == "POST":
        recipe_is_valid = form.is_valid()
        ingredients_are_valid = ingredient_formset.is_valid()
        if recipe_is_valid and ingredients_are_valid:
            with transaction.atomic():
                recipe = form.save()
                ingredient_formset.save()
            return redirect("recipe_detail", pk=recipe.pk)

    return render(
        request,
        "core/recipe_form.html",
        {
            "form": form,
            "ingredient_formset": ingredient_formset,
            "page_heading": "Edit recipe",
            "submit_label": "Save changes",
            "recipe": recipe,
        },
    )


@login_required(login_url="login")
@require_http_methods(["GET", "POST"])
def recipe_delete(request, pk):
    _require_recipe_permission(request, "delete")
    recipe = get_object_or_404(Recipe, pk=pk)
    if request.method == "POST":
        recipe.delete()
        return redirect("recipe_list")
    return render(request, "core/recipe_confirm_delete.html", {"recipe": recipe})


@login_required(login_url="login")
@require_GET
def meal_plan_week(request):
    week_value = request.GET.get("week")
    selected_date = parse_date(week_value) if week_value else timezone.localdate()
    if selected_date is None:
        messages.error(request, "That week could not be recognized. Showing the current week.")
        selected_date = timezone.localdate()

    week_start = selected_date - timedelta(days=selected_date.weekday())
    week_end = week_start + timedelta(days=6)
    meal_plans = MealPlan.objects.filter(
        user=request.user,
        date__range=(week_start, week_end),
    ).select_related("recipe")
    plans_by_slot = {
        (meal_plan.date, meal_plan.meal_type): meal_plan
        for meal_plan in meal_plans
    }

    days = []
    for day_offset in range(7):
        day = week_start + timedelta(days=day_offset)
        meals = [
            {
                "value": meal_type,
                "label": label,
                "plan": plans_by_slot.get((day, meal_type)),
            }
            for meal_type, label in MealPlan.MEAL_TYPES
        ]
        days.append({"date": day, "meals": meals})

    return render(
        request,
        "core/meal_plan_week.html",
        {
            "days": days,
            "week_start": week_start,
            "week_end": week_end,
            "previous_week": week_start - timedelta(days=7),
            "next_week": week_start + timedelta(days=7),
        },
    )


@login_required(login_url="login")
@require_http_methods(["GET", "POST"])
def meal_plan_create(request):
    initial = {}
    initial_date = parse_date(request.GET.get("date", ""))
    if initial_date:
        initial["date"] = initial_date
    meal_type = request.GET.get("meal_type")
    if meal_type in dict(MealPlan.MEAL_TYPES):
        initial["meal_type"] = meal_type

    form_data = request.POST if request.method == "POST" else None
    form = MealPlanForm(form_data, initial=initial, user=request.user)

    if request.method == "POST":
        if form.is_valid():
            meal_plan = form.save(commit=False)
            meal_plan.user = request.user
            try:
                with transaction.atomic():
                    meal_plan.save()
            except IntegrityError:
                form.add_error(
                    "meal_type",
                    "You already have a planned meal for this date and meal type.",
                )
                messages.error(request, "That meal slot is already planned.")
            else:
                messages.success(request, "Meal plan saved.")
                return redirect(
                    f"{reverse('meal_plan_week')}?week={meal_plan.date.isoformat()}"
                )
        else:
            messages.error(request, "Please correct the highlighted errors and try again.")

    return render(
        request,
        "core/meal_plan_form.html",
        {
            "form": form,
            "page_heading": "Add a planned meal",
            "submit_label": "Add meal",
            "has_recipes": Recipe.objects.exists(),
        },
    )


@login_required(login_url="login")
@require_http_methods(["GET", "POST"])
def meal_plan_edit(request, pk):
    meal_plan = get_object_or_404(MealPlan, pk=pk, user=request.user)
    form_data = request.POST if request.method == "POST" else None
    form = MealPlanForm(form_data, instance=meal_plan, user=request.user)

    if request.method == "POST":
        if form.is_valid():
            meal_plan = form.save(commit=False)
            meal_plan.user = request.user
            try:
                with transaction.atomic():
                    meal_plan.save()
            except IntegrityError:
                form.add_error(
                    "meal_type",
                    "You already have a planned meal for this date and meal type.",
                )
                messages.error(request, "That meal slot is already planned.")
            else:
                messages.success(request, "Meal plan updated.")
                return redirect(
                    f"{reverse('meal_plan_week')}?week={meal_plan.date.isoformat()}"
                )
        else:
            messages.error(request, "Please correct the highlighted errors and try again.")

    return render(
        request,
        "core/meal_plan_form.html",
        {
            "form": form,
            "page_heading": "Edit planned meal",
            "submit_label": "Save changes",
            "meal_plan": meal_plan,
            "has_recipes": Recipe.objects.exists(),
        },
    )


@login_required(login_url="login")
@require_http_methods(["GET", "POST"])
def meal_plan_delete(request, pk):
    meal_plan = get_object_or_404(MealPlan, pk=pk, user=request.user)
    if request.method == "POST":
        planned_date = meal_plan.date
        meal_plan.delete()
        messages.success(request, "Meal removed from your plan.")
        return redirect(f"{reverse('meal_plan_week')}?week={planned_date.isoformat()}")
    return render(request, "core/meal_plan_confirm_delete.html", {"meal_plan": meal_plan})


def _get_user_pantry(user):
    pantry, _ = Pantry.objects.get_or_create(user=user)
    return pantry


def _expiry_status(expiry_date, today):
    if expiry_date is None:
        return "no_expiry_date", "No Expiry Date", None

    days_remaining = (expiry_date - today).days
    if days_remaining < 0:
        return "expired", "Expired", days_remaining
    if days_remaining == 0:
        return "expiring_today", "Expiring Today", days_remaining
    if days_remaining <= 7:
        return "expiring_soon", "Expiring Soon", days_remaining
    return "safe", "Safe", days_remaining


def _sync_expiry_alert(pantry_item, user):
    if pantry_item.pantry.user_id != user.pk:
        raise PermissionDenied

    user_alerts = ExpiryAlert.objects.filter(pantry_item__pantry__user=user)
    if pantry_item.expiry_date is None:
        user_alerts.filter(pantry_item=pantry_item).delete()
        return None

    reminder_date = pantry_item.expiry_date - timedelta(days=7)
    alert, created = user_alerts.get_or_create(
        pantry_item=pantry_item,
        defaults={"alert_date": reminder_date, "is_sent": False},
    )
    if not created and alert.alert_date != reminder_date:
        alert.alert_date = reminder_date
        alert.is_sent = False
        alert.save(update_fields=("alert_date", "is_sent"))
    return alert


@login_required(login_url="login")
@require_GET
def pantry_dashboard(request):
    pantry = _get_user_pantry(request.user)
    all_items = PantryItem.objects.filter(pantry=pantry).select_related("ingredient")
    items = all_items
    search_query = request.GET.get("q", "").strip()
    selected_category = request.GET.get("category", "").strip()

    if search_query:
        items = items.filter(ingredient__name__icontains=search_query)
    if selected_category:
        items = items.filter(ingredient__category=selected_category)

    today = timezone.localdate()
    expiry_cutoff = today + timedelta(days=7)
    low_stock_items = list(
        all_items.filter(
            low_stock_threshold__isnull=False,
            quantity__lte=F("low_stock_threshold"),
        ).order_by("ingredient__name", "added_at")
    )
    inventory_items = list(
        items.order_by("ingredient__name", "expiry_date", "added_at")
    )
    for item in inventory_items:
        item.expiry_status_key, item.expiry_status, item.days_remaining = _expiry_status(
            item.expiry_date,
            today,
        )

    upcoming_items = list(
        all_items.filter(
            expiry_date__gte=today,
            expiry_date__lte=expiry_cutoff,
        ).select_related("ingredient").order_by("expiry_date", "ingredient__name")
    )
    for item in upcoming_items:
        item.expiry_status_key, item.expiry_status, item.days_remaining = _expiry_status(
            item.expiry_date,
            today,
        )
    categories = (
        all_items.exclude(ingredient__category="")
        .values_list("ingredient__category", flat=True)
        .distinct()
        .order_by("ingredient__category")
    )

    return render(
        request,
        "core/pantry_dashboard.html",
        {
            "pantry": pantry,
            "items": inventory_items,
            "total_items": all_items.count(),
            "unique_ingredients": all_items.values("ingredient_id").distinct().count(),
            "low_stock_items": low_stock_items,
            "low_stock_count": len(low_stock_items),
            "upcoming_items": upcoming_items,
            "categories": categories,
            "search_query": search_query,
            "selected_category": selected_category,
            "today": today,
        },
    )


@login_required(login_url="login")
@require_http_methods(["GET", "POST"])
def pantry_item_create(request):
    pantry = _get_user_pantry(request.user)
    form_data = request.POST if request.method == "POST" else None
    form = PantryItemForm(form_data)

    if request.method == "POST":
        if form.is_valid():
            with transaction.atomic():
                item = form.save(commit=False)
                item.pantry = pantry
                item.save()
                _sync_expiry_alert(item, request.user)
            messages.success(request, "Pantry item added.")
            return redirect("pantry_dashboard")
        messages.error(request, "Please correct the highlighted errors and try again.")

    return render(
        request,
        "core/pantry_item_form.html",
        {"form": form, "page_heading": "Add pantry item", "submit_label": "Add item"},
    )


@login_required(login_url="login")
@require_http_methods(["GET", "POST"])
def pantry_item_edit(request, pk):
    pantry = _get_user_pantry(request.user)
    item = get_object_or_404(PantryItem, pk=pk, pantry=pantry)
    form_data = request.POST if request.method == "POST" else None
    form = PantryItemForm(form_data, instance=item)

    if request.method == "POST":
        if form.is_valid():
            with transaction.atomic():
                item = form.save(commit=False)
                item.pantry = pantry
                item.save()
                _sync_expiry_alert(item, request.user)
            messages.success(request, "Pantry item updated.")
            return redirect("pantry_dashboard")
        messages.error(request, "Please correct the highlighted errors and try again.")

    return render(
        request,
        "core/pantry_item_form.html",
        {
            "form": form,
            "page_heading": "Edit pantry item",
            "submit_label": "Save changes",
            "item": item,
        },
    )


@login_required(login_url="login")
@require_http_methods(["GET", "POST"])
def pantry_item_delete(request, pk):
    pantry = _get_user_pantry(request.user)
    item = get_object_or_404(
        PantryItem.objects.select_related("ingredient"),
        pk=pk,
        pantry=pantry,
    )
    if request.method == "POST":
        item.delete()
        messages.success(request, "Pantry item removed.")
        return redirect("pantry_dashboard")
    return render(request, "core/pantry_item_confirm_delete.html", {"item": item})


@login_required(login_url="login")
@require_GET
def expiry_alert_list(request):
    today = timezone.localdate()
    pantry_items = PantryItem.objects.filter(
        pantry__user=request.user
    ).select_related("pantry", "ingredient").order_by(
        "expiry_date",
        "ingredient__name",
    )
    status_counts = {
        "expired": 0,
        "expiring_today": 0,
        "expiring_soon": 0,
        "safe": 0,
        "no_expiry_date": 0,
    }
    entries = []

    with transaction.atomic():
        for item in pantry_items:
            status_key, status_label, days_remaining = _expiry_status(
                item.expiry_date,
                today,
            )
            alert = _sync_expiry_alert(item, request.user)
            status_counts[status_key] += 1

            if days_remaining is None:
                remaining_label = "—"
            elif days_remaining < 0:
                overdue_days = abs(days_remaining)
                remaining_label = (
                    f"{overdue_days} day overdue"
                    if overdue_days == 1
                    else f"{overdue_days} days overdue"
                )
            elif days_remaining == 0:
                remaining_label = "Today"
            else:
                remaining_label = (
                    f"{days_remaining} day"
                    if days_remaining == 1
                    else f"{days_remaining} days"
                )

            entries.append(
                {
                    "item": item,
                    "alert": alert,
                    "status_key": status_key,
                    "status_label": status_label,
                    "days_remaining": days_remaining,
                    "remaining_label": remaining_label,
                }
            )

    ordered_statuses = (
        ("expired", "Expired"),
        ("expiring_today", "Expiring Today"),
        ("expiring_soon", "Expiring Soon"),
        ("safe", "Safe"),
        ("no_expiry_date", "No Expiry Date"),
    )
    summary_counts = [
        {
            "key": key,
            "label": label,
            "count": status_counts[key],
        }
        for key, label in ordered_statuses
    ]

    return render(
        request,
        "core/expiry_alerts.html",
        {"entries": entries, "summary_counts": summary_counts},
    )


def _leftover_expiry_status(use_by_date, today):
    if use_by_date is None:
        return "no-expiry-date", "No Expiry Date"

    days_remaining = (use_by_date - today).days
    if days_remaining < 0:
        return "expired", "Expired"
    if days_remaining == 0:
        return "expiring-today", "Expiring Today"
    if days_remaining <= 7:
        return "expiring-soon", "Expiring Soon"
    return "safe", "Safe"


@login_required(login_url="login")
@require_GET
def leftover_dashboard(request):
    today = timezone.localdate()
    cutoff_date = today + timedelta(days=7)
    user_leftovers = Leftover.objects.filter(user=request.user)
    available_leftovers = user_leftovers.filter(status="available")

    summary_counts = [
        {"label": "Total Leftovers", "count": user_leftovers.count(), "key": "total"},
        {"label": "Available", "count": available_leftovers.count(), "key": "available"},
        {
            "label": "Expiring Soon",
            "count": available_leftovers.filter(
                use_by_date__gt=today,
                use_by_date__lte=cutoff_date,
            ).count(),
            "key": "expiring-soon",
        },
        {
            "label": "Expired",
            "count": available_leftovers.filter(use_by_date__lt=today).count(),
            "key": "expired",
        },
        {
            "label": "Consumed",
            "count": user_leftovers.filter(status="consumed").count(),
            "key": "consumed",
        },
        {
            "label": "Discarded",
            "count": user_leftovers.filter(status="discarded").count(),
            "key": "discarded",
        },
    ]

    filter_form = LeftoverFilterForm(request.GET)
    leftovers = user_leftovers.select_related("recipe")
    if filter_form.is_valid():
        search = filter_form.cleaned_data["search"]
        selected_status = filter_form.cleaned_data["status"]

        if search:
            leftovers = leftovers.filter(food_name__icontains=search)
        if selected_status == "available":
            leftovers = leftovers.filter(status="available")
        elif selected_status in ("consumed", "discarded"):
            leftovers = leftovers.filter(status=selected_status)
        elif selected_status == "expired":
            leftovers = leftovers.filter(
                status="available",
                use_by_date__lt=today,
            )
        elif selected_status == "expiring_soon":
            leftovers = leftovers.filter(
                status="available",
                use_by_date__gt=today,
                use_by_date__lte=cutoff_date,
            )

    leftover_items = list(leftovers.order_by("use_by_date", "food_name"))
    for item in leftover_items:
        item.expiry_status_key, item.expiry_status = _leftover_expiry_status(
            item.use_by_date,
            today,
        )

    return render(
        request,
        "core/leftover_dashboard.html",
        {
            "leftovers": leftover_items,
            "summary_counts": summary_counts,
            "filter_form": filter_form,
            "has_filters": bool(request.GET.get("search") or request.GET.get("status")),
        },
    )


@login_required(login_url="login")
@require_http_methods(["GET", "POST"])
def leftover_create(request):
    form_data = request.POST if request.method == "POST" else None
    form = LeftoverForm(form_data)
    if request.method == "POST":
        if form.is_valid():
            leftover = form.save(commit=False)
            leftover.user = request.user
            leftover.save()
            messages.success(request, "Leftover added.")
            return redirect("leftover_dashboard")
        messages.error(request, "Please correct the highlighted errors and try again.")

    return render(
        request,
        "core/leftover_form.html",
        {
            "form": form,
            "page_heading": "Add leftover",
            "submit_label": "Add leftover",
        },
    )


@login_required(login_url="login")
@require_http_methods(["GET", "POST"])
def leftover_edit(request, pk):
    leftover = get_object_or_404(Leftover, pk=pk, user=request.user)
    form_data = request.POST if request.method == "POST" else None
    form = LeftoverForm(form_data, instance=leftover)
    if request.method == "POST":
        if form.is_valid():
            updated_leftover = form.save(commit=False)
            updated_leftover.user = request.user
            updated_leftover.save()
            messages.success(request, "Leftover updated.")
            return redirect("leftover_dashboard")
        messages.error(request, "Please correct the highlighted errors and try again.")

    return render(
        request,
        "core/leftover_form.html",
        {
            "form": form,
            "page_heading": "Edit leftover",
            "submit_label": "Save changes",
            "leftover": leftover,
        },
    )


@login_required(login_url="login")
@require_http_methods(["GET", "POST"])
def leftover_delete(request, pk):
    leftover = get_object_or_404(Leftover, pk=pk, user=request.user)
    if request.method == "POST":
        leftover.delete()
        messages.success(request, "Leftover deleted.")
        return redirect("leftover_dashboard")
    return render(
        request,
        "core/leftover_confirm_delete.html",
        {"leftover": leftover},
    )


@login_required(login_url="login")
@require_GET
def grocery_dashboard(request):
    search_query = request.GET.get("q", "").strip()
    all_lists = GroceryList.objects.filter(user=request.user)
    grocery_lists = all_lists.annotate(
        total_items=Count("items"),
        purchased_items=Count("items", filter=Q(items__is_purchased=True)),
        pending_items=Count("items", filter=Q(items__is_purchased=False)),
    )
    if search_query:
        grocery_lists = grocery_lists.filter(title__icontains=search_query)

    user_items = GroceryItem.objects.filter(grocery_list__user=request.user)
    return render(
        request,
        "core/grocery_dashboard.html",
        {
            "grocery_lists": grocery_lists.order_by("-created_at"),
            "search_query": search_query,
            "list_count": all_lists.count(),
            "total_items": user_items.count(),
            "purchased_count": user_items.filter(is_purchased=True).count(),
            "pending_count": user_items.filter(is_purchased=False).count(),
            "estimated_grocery_cost": _estimated_grocery_cost(user_items),
            "unpriced_item_count": user_items.filter(
                estimated_unit_price__isnull=True
            ).count(),
        },
    )


def _estimated_grocery_cost(items):
    total = Decimal("0.00")
    for item in items:
        if item.estimated_total is not None:
            total += item.estimated_total
    return total


@login_required(login_url="login")
@require_http_methods(["GET", "POST"])
def grocery_list_create(request):
    form_data = request.POST if request.method == "POST" else None
    form = GroceryListForm(form_data)
    if request.method == "POST":
        if form.is_valid():
            grocery_list = form.save(commit=False)
            grocery_list.user = request.user
            grocery_list.save()
            messages.success(request, "Grocery list created.")
            return redirect("grocery_list_detail", list_id=grocery_list.pk)
        messages.error(request, "Please correct the highlighted errors and try again.")

    return render(
        request,
        "core/grocery_list_form.html",
        {"form": form, "page_heading": "Create grocery list", "submit_label": "Create list"},
    )


@login_required(login_url="login")
@require_GET
def grocery_list_detail(request, list_id):
    grocery_list = get_object_or_404(GroceryList, pk=list_id, user=request.user)
    all_items = GroceryItem.objects.filter(grocery_list=grocery_list).select_related(
        "ingredient"
    )
    items = all_items
    search_query = request.GET.get("q", "").strip()
    selected_category = request.GET.get("category", "").strip()
    selected_status = request.GET.get("status", "")

    if search_query:
        items = items.filter(ingredient__name__icontains=search_query)
    if selected_category:
        items = items.filter(ingredient__category=selected_category)
    if selected_status == "purchased":
        items = items.filter(is_purchased=True)
    elif selected_status == "pending":
        items = items.filter(is_purchased=False)
    else:
        selected_status = ""

    categories = (
        all_items.exclude(ingredient__category="")
        .values_list("ingredient__category", flat=True)
        .distinct()
        .order_by("ingredient__category")
    )

    return render(
        request,
        "core/grocery_list_detail.html",
        {
            "grocery_list": grocery_list,
            "items": items.order_by("is_purchased", "ingredient__name", "added_at"),
            "total_items": all_items.count(),
            "purchased_count": all_items.filter(is_purchased=True).count(),
            "pending_count": all_items.filter(is_purchased=False).count(),
            "estimated_grocery_cost": _estimated_grocery_cost(all_items),
            "unpriced_item_count": all_items.filter(
                estimated_unit_price__isnull=True
            ).count(),
            "recordable_purchase_count": _eligible_purchase_items(
                grocery_list
            ).count(),
            "categories": categories,
            "search_query": search_query,
            "selected_category": selected_category,
            "selected_status": selected_status,
        },
    )


def _eligible_purchase_items(grocery_list):
    return (
        GroceryItem.objects.filter(
            grocery_list=grocery_list,
            is_purchased=True,
            purchase_records__isnull=True,
        )
        .select_related("ingredient")
        .order_by("pk")
    )


@login_required(login_url="login")
@require_http_methods(["GET", "POST"])
def purchase_create(request, list_id):
    grocery_list = get_object_or_404(GroceryList, pk=list_id, user=request.user)
    purchase = None

    if request.method == "POST":
        try:
            with transaction.atomic():
                eligible_items = list(
                    _eligible_purchase_items(grocery_list).select_for_update()
                )
                form = PurchaseRecordForm(
                    request.POST,
                    eligible_items=eligible_items,
                )
                if form.is_valid():
                    purchase = Purchase(
                        user=request.user,
                        subtotal=form.cleaned_data["subtotal"],
                        discount_amount=form.cleaned_data["discount_amount"],
                        final_total=form.cleaned_data["final_total"],
                        payment_method=form.cleaned_data["payment_method"],
                    )
                    purchase.full_clean()
                    purchase.save()

                    for line in form.cleaned_data["purchase_lines"]:
                        item = line["item"]
                        purchase_item = PurchaseItem(
                            purchase=purchase,
                            item_name=item.ingredient.name,
                            quantity=item.quantity,
                            unit=item.unit,
                            actual_unit_price=line["actual_unit_price"],
                            line_total=line["line_total"],
                            source_grocery_item=item,
                        )
                        purchase_item.full_clean()
                        purchase_item.save()
        except IntegrityError:
            purchase = None
            eligible_items = list(_eligible_purchase_items(grocery_list))
            form = PurchaseRecordForm(
                request.POST,
                eligible_items=eligible_items,
            )
            form.add_error(
                None,
                "One or more selected items have already been recorded in a purchase.",
            )
        except ValidationError:
            purchase = None
            eligible_items = list(_eligible_purchase_items(grocery_list))
            form = PurchaseRecordForm(
                request.POST,
                eligible_items=eligible_items,
            )
            form.add_error(
                None,
                "The purchase could not be saved because its values failed validation.",
            )

        if purchase:
            messages.success(request, "Purchase recorded.")
            return redirect("purchase_detail", pk=purchase.pk)

    else:
        eligible_items = list(_eligible_purchase_items(grocery_list))
        form = PurchaseRecordForm(eligible_items=eligible_items)

    return render(
        request,
        "core/purchase_form.html",
        {
            "form": form,
            "grocery_list": grocery_list,
            "eligible_items": eligible_items,
        },
    )


@login_required(login_url="login")
@require_GET
def purchase_history(request):
    purchases = (
        Purchase.objects.filter(user=request.user)
        .annotate(item_count=Count("items"))
        .order_by("-purchase_date", "-pk")
    )
    return render(
        request,
        "core/purchase_history.html",
        {"purchases": purchases},
    )


@login_required(login_url="login")
@require_GET
def purchase_detail(request, pk):
    purchase = get_object_or_404(
        Purchase.objects.filter(user=request.user).prefetch_related("items"),
        pk=pk,
    )
    return render(
        request,
        "core/purchase_detail.html",
        {"purchase": purchase},
    )


@login_required(login_url="login")
@require_http_methods(["GET", "POST"])
def grocery_item_create(request, list_id):
    grocery_list = get_object_or_404(GroceryList, pk=list_id, user=request.user)
    form_data = request.POST if request.method == "POST" else None
    form = GroceryItemForm(form_data)

    if request.method == "POST":
        if form.is_valid():
            with transaction.atomic():
                item = form.save(commit=False)
                item.grocery_list = grocery_list
                item.is_purchased = False
                item.save()
            messages.success(request, "Grocery item added.")
            return redirect("grocery_list_detail", list_id=grocery_list.pk)
        messages.error(request, "Please correct the highlighted errors and try again.")

    return render(
        request,
        "core/grocery_item_form.html",
        {
            "form": form,
            "grocery_list": grocery_list,
            "page_heading": "Add grocery item",
            "submit_label": "Add item",
        },
    )


@login_required(login_url="login")
@require_http_methods(["GET", "POST"])
def grocery_item_edit(request, list_id, item_id):
    grocery_list = get_object_or_404(GroceryList, pk=list_id, user=request.user)
    item = get_object_or_404(GroceryItem, pk=item_id, grocery_list=grocery_list)
    form_data = request.POST if request.method == "POST" else None
    form = GroceryItemForm(form_data, instance=item)

    if request.method == "POST":
        if form.is_valid():
            with transaction.atomic():
                item = form.save(commit=False)
                item.grocery_list = grocery_list
                item.save()
            messages.success(request, "Grocery item updated.")
            return redirect("grocery_list_detail", list_id=grocery_list.pk)
        messages.error(request, "Please correct the highlighted errors and try again.")

    return render(
        request,
        "core/grocery_item_form.html",
        {
            "form": form,
            "grocery_list": grocery_list,
            "page_heading": "Edit grocery item",
            "submit_label": "Save changes",
            "item": item,
        },
    )


@login_required(login_url="login")
@require_http_methods(["GET", "POST"])
def grocery_item_delete(request, list_id, item_id):
    grocery_list = get_object_or_404(GroceryList, pk=list_id, user=request.user)
    item = get_object_or_404(
        GroceryItem.objects.select_related("ingredient"),
        pk=item_id,
        grocery_list=grocery_list,
    )
    if request.method == "POST":
        item.delete()
        messages.success(request, "Grocery item removed.")
        return redirect("grocery_list_detail", list_id=grocery_list.pk)
    return render(
        request,
        "core/grocery_item_confirm_delete.html",
        {"grocery_list": grocery_list, "item": item},
    )


@login_required(login_url="login")
@require_POST
def grocery_item_purchase(request, list_id, item_id):
    grocery_list = get_object_or_404(GroceryList, pk=list_id, user=request.user)
    item = get_object_or_404(GroceryItem, pk=item_id, grocery_list=grocery_list)
    form = GroceryPurchaseForm(request.POST)
    if form.is_valid():
        item.is_purchased = form.cleaned_data["is_purchased"]
        item.save(update_fields=["is_purchased"])
        if item.is_purchased:
            messages.success(request, f"{item.ingredient.name} marked as purchased.")
        else:
            messages.success(request, f"{item.ingredient.name} marked as not purchased.")
    else:
        messages.error(request, "The purchased status could not be updated.")
    return redirect("grocery_list_detail", list_id=grocery_list.pk)


@login_required(login_url="login")
@require_POST
def grocery_transfer_purchased(request, list_id):
    grocery_list = get_object_or_404(GroceryList, pk=list_id, user=request.user)
    transferred_count = 0

    with transaction.atomic():
        purchased_items = list(
            GroceryItem.objects.select_for_update()
            .filter(grocery_list=grocery_list, is_purchased=True)
            .select_related("ingredient")
        )
        if purchased_items:
            pantry, _ = Pantry.objects.get_or_create(user=request.user)
            PantryItem.objects.bulk_create(
                [
                    PantryItem(
                        pantry=pantry,
                        ingredient=item.ingredient,
                        quantity=item.quantity,
                        unit=item.unit,
                    )
                    for item in purchased_items
                ]
            )
            GroceryItem.objects.filter(
                grocery_list=grocery_list,
                pk__in=[item.pk for item in purchased_items],
                is_purchased=True,
            ).delete()
            transferred_count = len(purchased_items)

    if transferred_count:
        messages.success(
            request,
            f"{transferred_count} purchased item(s) transferred to your pantry and removed from this list.",
        )
    else:
        messages.warning(request, "There are no purchased items to transfer.")
    return redirect("grocery_list_detail", list_id=grocery_list.pk)


@login_required(login_url="login")
@require_http_methods(["GET", "POST"])
def grocery_list_delete(request, list_id):
    grocery_list = get_object_or_404(GroceryList, pk=list_id, user=request.user)
    if request.method == "POST":
        grocery_list.delete()
        messages.success(request, "Grocery list deleted.")
        return redirect("grocery_dashboard")
    return render(
        request,
        "core/grocery_list_confirm_delete.html",
        {"grocery_list": grocery_list},
    )
