from pathlib import Path

from fastapi.templating import Jinja2Templates

from app.web import formatting
from app.web.forms import MARKETPLACES

templates = Jinja2Templates(directory=Path(__file__).with_name("templates"))
templates.env.filters.update(
    money=formatting.money, percent=formatting.percent, day=formatting.day
)
templates.env.globals.update(expense_names=formatting.EXPENSE_NAMES, marketplaces=MARKETPLACES)
