"""Transparent scenario calculations; missing inputs remain unknown."""
import math


def number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def payback(capex, net):
    if not number(net): return None, 'insufficient_data'
    if net <= 0: return None, 'no_payback'
    if not number(capex) or capex < 0: return None, 'insufficient_data'
    return capex / net * 12, 'estimated'


def estimate(physical, tariff=None, *, capex=None, opex=None, night_tariff=None, night_share=None):
    """Estimate a single resource scenario. Shares are fractions, prices rub/unit."""
    for v in (physical, tariff, capex, opex, night_tariff, night_share):
        if v is not None and not number(v): raise ValueError('non-finite or non-numeric input')
    if physical is not None and physical < 0: raise ValueError('negative physical savings')
    if any(v is not None and v < 0 for v in (tariff, capex, night_tariff)): raise ValueError('negative price or capex')
    if night_share is not None and not 0 <= night_share <= 1: raise ValueError('invalid night share')
    effective = tariff
    if night_tariff is not None and night_share is None:
        effective = None
    if night_share is not None:
        effective = (tariff * (1-night_share) + night_tariff * night_share) if tariff is not None and night_tariff is not None else None
    gross = physical * effective if physical is not None and effective is not None else None
    net = gross - opex if gross is not None and opex is not None else None
    months, status = payback(capex, net)
    return {'physical_savings':physical, 'effective_tariff_rub':effective, 'annual_gross_savings_rub':gross,
            'annual_net_savings_rub':net, 'capex_rub':capex, 'additional_annual_opex_rub':opex,
            'payback_months':months, 'payback_status':status}


def equipment_savings(quantity, old_power_kw, new_power_kw, annual_hours):
    values=(quantity, old_power_kw, new_power_kw, annual_hours)
    if any(not number(x) or x < 0 for x in values) or new_power_kw > old_power_kw or annual_hours > 8784:
        raise ValueError('invalid equipment scenario')
    return quantity * (old_power_kw-new_power_kw) * annual_hours


def sequential_savings(baseline, fractions):
    if not number(baseline) or baseline < 0 or any(not number(x) or not 0 <= x <= 1 for x in fractions):
        raise ValueError('invalid sequential scenario')
    remainder=baseline
    for fraction in fractions: remainder *= 1-fraction
    return {'savings':baseline-remainder, 'remaining':remainder}
