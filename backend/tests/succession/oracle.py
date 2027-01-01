"""엔진을 검산하는 두 번째 계산기. 엔진 코드를 하나도 불러오지 않고, 누진공제표와 정수 계산으로 따로 짰다.

같은 규칙을 다른 방식으로 두 번 짜서 무작위 사례에서 원 단위까지 맞는지 본다. 규칙의 해석이 둘 다 틀렸을 가능성은 남는다.
"""
from fractions import Fraction as F

E8 = 100_000_000
# 국세청 세율표의 (상한, 세율 %, 누진공제)
ESTATE = [(1 * E8, 10, 0), (5 * E8, 20, 10_000_000), (10 * E8, 30, 60_000_000), (30 * E8, 40, 160_000_000), (None, 50, 460_000_000)]
INCOME = [(14_000_000, 6, 0), (50_000_000, 15, 1_260_000), (88_000_000, 24, 5_760_000), (150_000_000, 35, 15_440_000),
          (300_000_000, 38, 19_940_000), (500_000_000, 40, 25_940_000), (1_000_000_000, 42, 35_940_000), (None, 45, 65_940_000)]


def quick(base, table, add=0):
    base = max(F(base), F(0))
    for top, rate, minus in table:
        if top is None or base <= top:
            return base * (rate + add) / 100 - minus


def gift(prior_base, amount, used, limit, skip=False, minor_big=False):
    """(세금, 이번 과세표준, 쓴 공제, 할증 전 산출세액)"""
    ded = min(F(amount), max(F(limit) - used, F(0)))
    base = F(amount) - ded
    calc = quick(prior_base + base, ESTATE) - quick(prior_base, ESTATE)
    add = F(40 if minor_big else 30, 100) if skip else 0
    return calc * (1 + add) * F(97, 100), base, ded, calc


def estate(net, gifts_all, gifts_heir, gift_base, gift_tax, spouse, kids, elderly_kids, minor_years, fin, legal=None, took=None, spouse_gift_base=0):
    value = max(F(net), F(0)) + gifts_all
    personal = 2 * E8 + 5000_0000 * kids + 5000_0000 * elderly_kids + 1000_0000 * minor_years
    basic = max(F(personal), F(5 * E8))
    sp = F(0)
    if spouse:
        cap = min(max((max(F(net), F(0)) + gifts_heir) * legal - spouse_gift_base, F(0)), F(30 * E8))
        sp = max(min(F(took), cap), F(5 * E8))
    fin = max(F(fin), F(0))
    f = fin if fin <= 2000_0000 else min(max(fin / 5, F(2000_0000)), F(2 * E8))
    ceiling = value - gift_base if value > 5 * E8 else value
    ded = min(basic + sp + f, max(ceiling, F(0)))
    base = max(value - ded, F(0))
    gross = quick(base, ESTATE)
    credit = min(F(gift_tax), gross * F(gift_base) / base if base > 0 else F(0), gross)
    return (gross - credit) * F(97, 100)


def land_year(sales, year):
    """한 사람이 한 해에 판 토지·상가. sales = [(차익, 보유연수, 비사업용)]. 소득세법 제104조 제5항의 비교과세."""
    left, items = F(2_500_000), []
    for gain, held, idle in sales:
        gain = max(F(gain), F(0))
        rate = min(F(2 * held, 100), F(30, 100)) if held >= 3 and not (idle and year >= 2028) else F(0)
        income = gain * (1 - rate)
        cut = min(left, income)
        left -= cut
        items.append((income - cut, held, (20 if year >= 2028 else 10) if idle else 0))
    whole = quick(sum(b for b, _, _ in items), INCOME)
    group, brief = {}, F(0)
    for b, held, add in items:
        flat = F(50 if held < 1 else 40, 100) * b if held < 2 else F(0)
        if flat > quick(b, INCOME, add):
            brief += flat
        else:
            group[add] = group.get(add, F(0)) + b
    return max(whole, sum(quick(b, INCOME, a) for a, b in group.items()) + brief) * F(11, 10)
