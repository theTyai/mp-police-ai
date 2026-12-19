"""Department picker: a question can search fewer of the officer's departments, never more."""
import pytest
from fastapi import HTTPException

from backend.security import CurrentUser

PRINCIPAL = CurrentUser(1, "principal", "Principal", "principal", ["D01", "D02", "D03", "HQ"])
DEPT1 = CurrentUser(2, "dept1", "Officer", "department_user", ["D01"])


def test_no_choice_keeps_full_scope():
    assert PRINCIPAL.narrowed(None) is PRINCIPAL


def test_subset_is_kept_in_officer_order():
    u = PRINCIPAL.narrowed(["D03", "D01"], include_private=False)
    assert u.departments == ["D01", "D03"] and u.private_owner == 0


def test_cannot_add_a_department_without_access():
    u = DEPT1.narrowed(["D01", "D02", "D03"])
    assert u.departments == ["D01"]


def test_only_foreign_departments_is_refused():
    with pytest.raises(HTTPException) as e:
        DEPT1.narrowed(["D02"])
    assert e.value.status_code == 400


def test_principal_private_only():
    u = PRINCIPAL.narrowed([], include_private=True)
    assert u.departments == [] and u.private_owner == 1
