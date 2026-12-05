# 404 Hunger Not Found

> **Eat Smart. Plan Better. Stay Full.**

**Course:** CSE 347 — Information Analysis and System Design

**Live website:** [https://404-hunger-not-found.hostless.app](https://404-hunger-not-found.hostless.app)  
**GitHub repository:** [https://github.com/nazmulaminshad-hub/404-hunger-not-found](https://github.com/nazmulaminshad-hub/404-hunger-not-found)

## 1. Project Overview

404 Hunger Not Found is a web-based meal planning and grocery management system. It brings meal plans, recipes, grocery lists, pantry inventory, food budgets, leftovers, and household food preferences together in one Django application.

## 2. Project Objectives

- Help users plan meals for the week and keep track of recipes.
- Organize grocery needs and record purchases.
- Track pantry quantities, low-stock thresholds, and expiry information.
- Record food budgets and expenses.
- Track leftovers and family food preferences.
- Provide dashboard summaries and date-filtered reports.

## 3. Key Features

- **Accounts and profiles:** Registration, login, logout, and profile editing for first name, last name, email, and address.
- **Dashboard:** Today's meals, a Monday-to-Sunday meal overview, grocery totals and purchase status, and other user-specific summaries.
- **Recipes:** Search and view recipes, ingredients, quantities, preparation and cooking times, and servings. Recipe changes require the relevant Django model permission.
- **Meal planning:** Plan breakfast, lunch, dinner, or snacks using recipes, dates, and serving counts.
- **Groceries and purchase history:** Manage grocery lists and item status, record purchases and actual prices, and transfer purchased items to the pantry.
- **Pantry and expiry information:** Track ingredient quantities and units, optional low-stock thresholds, and expiry dates.
- **Budget tracking:** Maintain monthly budgets, record expenses, and review budget summaries.
- **Leftovers:** Track stored food, quantities, status, and use-by dates.
- **Family preferences:** Maintain family members and their dietary preferences or restrictions.
- **Reports and exports:** Review date-filtered meal, budget, pantry, leftover, and grocery activity; export reports as CSV or PDF.

## 4. Technology Stack

- Python (the project does not pin a Python version)
- Django 5.2.x
- SQLite for local development
- PostgreSQL for non-debug deployments configured with `DATABASE_URL`
- Django templates, HTML, CSS, and JavaScript
- Bootstrap 5.3.3, loaded from a CDN
- ReportLab for PDF report generation
- WhiteNoise for production static-file serving
- Gunicorn as the WSGI server dependency
- `dj-database-url` and Psycopg for PostgreSQL configuration and connectivity

The current templates use CSS-based report visualizations. Chart.js is not referenced by the inspected application source.

## 5. System Architecture

The application follows Django's model-template-view structure:

- `config/` contains project settings, root URL configuration, and the WSGI entry point.
- `core/` contains the application models, forms, views, URLs, migrations, templates, static stylesheets, scripts, and image assets.
- Django ORM models describe application data and relationships.
- Django templates render server-generated pages; Bootstrap and the project's CSS provide the responsive presentation.
- In local development, `DEBUG=True` selects SQLite. With `DEBUG=False`, settings require a PostgreSQL `DATABASE_URL`.
- In non-debug mode, WhiteNoise is inserted after Django's `SecurityMiddleware` to serve collected static files.

```text
config/
  settings.py
  urls.py
  wsgi.py
core/
  forms.py
  models.py
  views.py
  urls.py
  migrations/
  templates/core/
  static/core/
manage.py
requirements.txt
```

## 6. Database Overview

The project uses Django's built-in `User` model along with the following application models:

| Model | Main relationships and purpose |
|---|---|
| `UserProfile` | One-to-one with `User`; stores address and existing household and phone fields. The profile form manages name, email, and address. |
| `FamilyMember` | Belongs to a `UserProfile`; `FamilyFoodPreference` belongs to a family member and can reference an ingredient or custom text. |
| `Ingredient` | Shared ingredient catalog referenced by recipe ingredients, pantry items, grocery items, and family preferences. |
| `Recipe` and `RecipeIngredient` | A recipe is associated with ingredients through `RecipeIngredient`, which stores quantity and unit. |
| `MealPlan` | Belongs to a user and a recipe; has a uniqueness constraint for a user's date and meal type. |
| `Pantry` and `PantryItem` | A pantry belongs to one user; pantry items reference a pantry and ingredient. `ExpiryAlert` is one-to-one with a pantry item. |
| `GroceryList` and `GroceryItem` | A grocery list belongs to a user; its items reference the list and an ingredient. |
| `Purchase` and `PurchaseItem` | A purchase belongs to a user; purchase items belong to a purchase and may reference a source grocery item. |
| `Budget` and `BudgetExpense` | A budget belongs to a user; expenses belong to a budget. A user can have one budget per month and year. |
| `Leftover` | Belongs to a user and may optionally reference a recipe. |

The application migrations are in `core/migrations/`. Local development uses the SQLite database configured at the project root; production settings select PostgreSQL from the supplied connection URL.

## 7. Authentication and User Data Isolation

Registration and login use Django's authentication forms and user model. User-specific pages require authentication and filter or resolve records using the authenticated user or their owned parent record. This applies to meal plans, pantry items, grocery lists, purchases, budgets, expenses, profile data, family records, leftovers, and reports.

Recipe viewing is available through the shared recipe catalog; recipe creation, editing, and deletion require authentication and the corresponding Django model permission. Logout accepts POST requests and is protected by Django's CSRF middleware.

## 8. Security Measures

- `DJANGO_SECRET_KEY` is required when `DJANGO_DEBUG` is false; the key is not stored in this README.
- Production settings default to `DEBUG=False`; local development should explicitly set `DJANGO_DEBUG=true`.
- `DJANGO_ALLOWED_HOSTS` controls accepted hostnames, and `DJANGO_CSRF_TRUSTED_ORIGINS` accepts comma-separated origins.
- HTTPS redirection and secure session and CSRF cookies default on when `DEBUG=False`.
- HSTS defaults to one year; subdomain inclusion and browser preload are disabled by default.
- In production, Django trusts `HTTP_X_FORWARDED_PROTO=https` from the HTTPS reverse proxy.
- Django's CSRF middleware, built-in password validators, authentication decorators, and model permissions are enabled.
- Production database URLs are parsed with SSL required, and non-PostgreSQL database URLs are rejected.
- `.gitignore` excludes local environment files and SQLite databases.

These settings do not by themselves establish commercial production readiness. Deployment environment values and the hosting configuration must be managed securely.

## 9. Installation and Local Setup (Windows)

From the project directory, create and activate a virtual environment and install the listed dependencies:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

Select local development mode, prepare the local SQLite schema, and start Django's development server:

```powershell
$env:DJANGO_DEBUG = "true"
python manage.py migrate
python manage.py runserver
```

Open `http://127.0.0.1:8000/` in a browser. Local mode uses SQLite. Do not put a production database URL in a local environment.

## 10. Environment Variables

Set environment variables through the local shell or deployment platform. This section documents names and purposes only; it contains no credential values.

| Variable | Purpose |
|---|---|
| `DJANGO_DEBUG` | Selects debug or non-debug behavior. Use non-debug mode in deployment. |
| `DJANGO_SECRET_KEY` | Required Django signing key when debug is disabled. Keep it private. |
| `DJANGO_ALLOWED_HOSTS` | Comma-separated allowed hostnames. |
| `DJANGO_CSRF_TRUSTED_ORIGINS` | Comma-separated trusted origins, including their scheme. |
| `DATABASE_URL` | Required in non-debug mode; must identify a PostgreSQL database. SSL is required by the settings. |
| `DJANGO_SECURE_SSL_REDIRECT` | Optional override for HTTPS redirection. |
| `DJANGO_SESSION_COOKIE_SECURE` | Optional override for secure session cookies. |
| `DJANGO_CSRF_COOKIE_SECURE` | Optional override for secure CSRF cookies. |
| `DJANGO_SECURE_HSTS_SECONDS` | Optional HSTS duration override. |
| `DJANGO_SECURE_HSTS_INCLUDE_SUBDOMAINS` | Optional HSTS subdomain policy override. |
| `DJANGO_SECURE_HSTS_PRELOAD` | Optional HSTS preload policy override. |

## 11. Running the Application

For local development, use `python manage.py runserver` after setting `DJANGO_DEBUG=true` and applying local migrations.

The WSGI application is `config.wsgi:application`. A production process can be started with:

```text
gunicorn config.wsgi:application
```

Production deployment must provide the required environment variables and collect static files as part of its deployment process:

```text
python manage.py collectstatic --noinput
```

## 12. Testing Information

Verified on **2026-12-05** in local development mode:

- `python manage.py test`: **93 tests passed**.
- `python manage.py check`: **no issues identified**.

An isolated `python manage.py check --deploy` run reported Django warnings `security.W005` and `security.W021` because HSTS subdomain inclusion and preload are disabled. The check used temporary local-only settings, not Hostless production values. Automated tests do not replace manual browser testing.

## 13. Live Deployment

- **Platform:** Hostless
- **Live website:** [https://404-hunger-not-found.hostless.app](https://404-hunger-not-found.hostless.app)
- **Source repository:** [https://github.com/nazmulaminshad-hub/404-hunger-not-found](https://github.com/nazmulaminshad-hub/404-hunger-not-found)

The project settings support a Hostless-provided PostgreSQL `DATABASE_URL` and HTTPS reverse-proxy headers. The live URL is included as supplied for this project; this README does not certify current availability or deployment configuration.

## 14. Project Limitations and Notes

- Python's exact supported version is not pinned in the project dependency files.
- The project does not include Hostless-specific deployment manifests in the repository.
- A local SQLite database is not automatically transferred to the production PostgreSQL database.
- The recipe image field stores a URL; the application does not configure uploaded-media storage.
- Bootstrap is loaded from a CDN, so its assets require network access in the browser.
- Chart.js is not used by the inspected templates or static scripts.
- This is a university project and is not represented as a commercially production-ready service.

## 15. Academic Project Information

- **Project:** 404 Hunger Not Found
- **Tagline:** Eat Smart. Plan Better. Stay Full.
- **Course:** CSE 347 — Information Analysis and System Design
- **Institution, instructor, academic term, and team members:** Not provided.
