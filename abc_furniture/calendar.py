"""Weekdays only: deliberately no national holiday calendar."""
from datetime import date, timedelta
import calendar

def workday(day):
    return date.fromisoformat(day).weekday() < 5

def add_workdays(day, count):
    current = date.fromisoformat(day)
    while count:
        current += timedelta(days=1)
        if current.weekday() < 5:
            count -= 1
    return current.isoformat()

def due_date(day, days):
    current = date.fromisoformat(day) + timedelta(days=days)
    while current.weekday() >= 5:
        current += timedelta(days=1)
    return current.isoformat()

def month_end(month):
    y, m = map(int, month.split('-'))
    return date(y, m, calendar.monthrange(y, m)[1]).isoformat()

def previous_month(month):
    y, m = map(int, month.split('-'))
    return f'{y-1}-12' if m == 1 else f'{y}-{m-1:02d}'
