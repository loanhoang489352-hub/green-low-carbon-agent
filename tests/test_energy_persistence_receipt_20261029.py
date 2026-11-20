"""A failed persistence operation cannot produce an OK save receipt."""
import pytest


def test_household_storage_failure_is_explicit(monkeypatch):
    from agent.energy import delegation, household_store
    from server.errors import APIError
    from server.routers.energy import _save_profile_impl
    monkeypatch.setattr(delegation,'get_delegation_level',lambda *a:0)
    monkeypatch.setattr(household_store,'save_profile',lambda *a:False)
    with pytest.raises(APIError) as failure:
        _save_profile_impl(None,{'family_size':3},'synthetic-owner')
    assert failure.value.code=='DEPENDENCY_DOWN'
