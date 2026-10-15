import dataclasses
import re
from datetime import datetime
from decimal import Decimal
from enum import Enum
from typing import Any, Dict, List

from dataclass_wizard import Alias, DataclassWizard
from django.utils.timezone import get_current_timezone


class DataClass(DataclassWizard):

    @classmethod
    def get_bare_keys(cls):
        return [field.name for field in dataclasses.fields(cls)]

    @classmethod
    def get_keys(cls) -> List[str]:
        return list(
            set(cls.get_bare_keys() + cls.get_extra_keys()) - set(cls.get_omit_keys())
        )

    @classmethod
    def get_extra_keys(cls) -> List[str]:
        return []

    @classmethod
    def get_omit_keys(cls) -> List[str]:
        return []

    @property
    def extra_fields(self) -> Dict[str, Any]:
        return {key: getattr(self, key) for key in self.get_extra_keys()}

    def to_dict(self, base: bool = False, *args, **kwargs):
        # superclass method converts datetimes to ISO strings
        # data = super().to_dict(*args, **kwargs)
        # use asdict instead, preserving types
        data = dataclasses.asdict(self)

        # Add extra_fields, which are properties, not dataclass fields
        if not base:
            data.update(self.extra_fields)

        for key in self.get_omit_keys():
            del data[key]

        return data


class DataClient:
    def fetch(self, id: str, **kwargs) -> DataClass:
        raise NotImplementedError  # pragma: no cover


class EskatReportType(Enum):
    F1 = "F1"
    F4 = "F4"
    F10 = "F10"


class EskatTaxScope(Enum):
    FULL = "FULL"
    LIM = "LIM"


class EskatResponse(DataClass):
    pass


class EskatTaxResponse(EskatResponse):
    cpr: str = Alias(load="cprnumber")
    cpr_dashed: str = Alias(load="cprnumberdashed")
    tax_year: int = Alias(load="taxYear")

    @classmethod
    def get_extra_keys(cls) -> List[str]:
        return ["tax_year_minus_1", "tax_year_minus_2"]

    @property
    def tax_year_minus_1(self) -> int:
        return self.tax_year - 1

    @property
    def tax_year_minus_2(self) -> int:
        return self.tax_year - 2


class EskatTaxCard(EskatTaxResponse):

    personal_deduction: Decimal = Alias(load="personalDeduction")
    used_deduct_before_valid_date: Decimal = Alias(load="useddeductbeforevaliddate")
    business_share_result: Decimal = Alias(load="businessShareResult")
    old_debt_plus_interest: Decimal = Alias(load="oldDebtPlusInterest")
    gross_without_catchsale: Decimal = Alias(load="grossWithoutCatchsale")
    gross_with_catchsale: Decimal = Alias(load="grossWithCatchsale")
    emp_name: str = Alias(load="empName")
    emp_department: str = Alias(load="empDepartment")
    emp_department_full_name: str = Alias(load="empDepartmentFullname")
    deduction_per_day: Decimal = Alias(load="deductionPerDay")
    deduction_per_week: Decimal = Alias(load="deductionPerWeek")
    deduction_per_month: Decimal = Alias(load="deductionPerMonth")
    free_card_amount: Decimal | str = Alias(load="freeCardAmount")
    tax_percent: int = Alias(load="taxPercent")
    catchsale_percent: int = Alias(load="catchSalePercent")
    sent_to_employer: bool = Alias(load="sentToEmployer")
    _valid_date: datetime = Alias(load="validDate")
    _registration_date: datetime = Alias(load="regDate")
    full_name: str = Alias(load="fullname")
    full_address: str = Alias(load="fulladress")
    postcode: str = Alias(load="postcode")
    municipality_name: str = Alias(load="municipalityname")
    municipality_short_name: str = Alias(load="municipalityshortname")
    municipality_number: int = Alias(load="municipalityno")

    expect_a_income: bool = Alias(load="expectaincome")
    old_debt: Decimal = Alias(load="olddebt")
    capital_income: Decimal = Alias(load="capitalincome")
    education_support_income: Decimal = Alias(load="educationsupportincome")
    care_fee_income: Decimal = Alias(load="carefeeincome")
    other_b_income: Decimal = Alias(load="otherbincome")

    capital_deduction: Decimal = Alias(load="capitaldeduction")
    esu_bsu_deduction: Decimal = Alias(load="esubsudeduction")
    esu_deduction: Decimal = Alias(load="esudeduction")
    bsu_deduction: Decimal = Alias(load="bsudeduction")
    union_deduction: Decimal = Alias(load="uniondeduction")
    pension_payment_income: Decimal = Alias(load="pensionpaymentincome")

    care_fee_deduction: Decimal = Alias(load="carefeededuction")
    other_deduction: Decimal = Alias(load="otherdeduction")
    deduction_before_catch: Decimal = Alias(load="deductionbeforecatch")
    assessment_deduction: Decimal = Alias(load="assessmentdeduction")
    total_deduction: Decimal = Alias(load="totaldeduction")
    a_tax_deduction: Decimal = Alias(load="ataxdeduction")

    business_turnover: Decimal = Alias(load="businessturnover")
    catchsale_factory_income: Decimal = Alias(load="catchsalefactoryincome")
    catchsale_market_income: Decimal = Alias(load="catchsalemarketincome")
    goods_consumption: Decimal = Alias(load="goodsconsumption")
    operating_costs_catchsale: Decimal = Alias(load="operatingcostscatchsale")
    operating_expenses_own_company: Decimal = Alias(load="operatingexpensesowncompany")
    tax_depreciation: Decimal = Alias(load="taxdepreciation")
    business_interests: Decimal = Alias(load="businessinterests")
    business_interest_income: Decimal = Alias(load="businessinterestincome")
    business_interest_deduction: Decimal = Alias(load="businessinterestdeduction")
    extraordinary_postings: Decimal = Alias(load="extraordinarypostings")
    extraordinary_income: Decimal = Alias(load="extraordinaryincome")
    extraordinary_deduction: Decimal = Alias(load="extraordinarydeduction")
    share_business_amount: Decimal = Alias(load="sharebusinessamount")
    b_tax: Decimal = Alias(load="btax")

    @classmethod
    def get_extra_keys(cls) -> List[str]:
        return super().get_extra_keys() + [
            "deduction_per_2_weeks",
            "valid_date",
            "registration_date",
            "address_lines",
        ]

    @classmethod
    def get_omit_keys(cls) -> List[str]:
        return ["_valid_date", "_registration_date"]

    @property
    def deduction_per_2_weeks(self) -> Decimal | None:
        return 2 * self.deduction_per_week

    @property
    def valid_date(self):
        return self._valid_date.replace(tzinfo=get_current_timezone())

    @property
    def registration_date(self):
        return self._registration_date.replace(tzinfo=get_current_timezone())

    @property
    def address_lines(self) -> str | None:
        if self.full_address:
            return "\n".join(re.split(r", (?=\d{4})", self.full_address))
        return None


class EskatAdvanceTaxRegistrationCvrItem(EskatResponse):
    cvr: str = Alias(load="cvrnumber")
    cpr: str = Alias(load="cprnumber")
    cvr_name: str = Alias(load="cvrname")


class EskatAdvanceTaxRegistration(EskatTaxResponse):
    full_name: str = Alias(load="fullname")
    full_address: str = Alias(load="fulladress")
    postcode: str = Alias(load="postcode")
    municipality_name: str = Alias(load="municipalityname")
    municipality_short_name: str = Alias(load="municipalityshortname")
    municipality_code: str = Alias(load="municipalityno")

    pin_code: str = Alias(load="pincode")
    tax_scope: str = Alias(load="taxscope")
    _valid_date: datetime = Alias(load="validDate")
    _registration_date: datetime = Alias(load="regDate")

    expect_a_income: bool = Alias(load="expectaincome")

    personal_deduction: Decimal | None = Alias(load="personalDeduction")
    used_deduct_before_valid_date: Decimal | None = Alias(
        load="useddeductbeforevaliddate", default=None
    )
    business_share_result: Decimal | None = Alias(
        load="businessShareResult", default=None
    )
    old_debt: Decimal | None = Alias(load="olddebt", default=None)
    old_debt_plus_interest: Decimal | None = Alias(
        load="oldDebtPlusInterest", default=None
    )
    gross_without_catchsale: Decimal | None = Alias(
        load="grossWithoutCatchsale", default=None
    )
    gross_with_catchsale: Decimal | None = Alias(
        load="grossWithCatchsale", default=None
    )
    capital_income: Decimal | None = Alias(load="capitalincome", default=None)
    education_support_income: Decimal | None = Alias(
        load="educationsupportincome", default=None
    )
    care_fee_income: Decimal | None = Alias(load="carefeeincome", default=None)
    other_b_income: Decimal | None = Alias(load="otherbincome", default=None)
    capital_deduction: Decimal | None = Alias(load="capitaldeduction", default=None)
    esu_bsu_deduction: Decimal | None = Alias(load="esubsudeduction", default=None)
    esu_deduction: Decimal | None = Alias(load="esudeduction", default=None)
    bsu_deduction: Decimal | None = Alias(load="bsudeduction", default=None)
    union_deduction: Decimal | None = Alias(load="uniondeduction", default=None)
    pension_payment_income: Decimal | None = Alias(
        load="pensionpaymentincome", default=None
    )
    care_fee_deduction: Decimal | None = Alias(load="carefeededuction", default=None)
    other_deduction: Decimal | None = Alias(load="otherdeduction", default=None)
    deduction_before_catch: Decimal | None = Alias(
        load="deductionbeforecatch", default=None
    )
    assessment_deduction: Decimal | None = Alias(
        load="assessmentdeduction", default=None
    )
    total_deduction: Decimal | None = Alias(load="totaldeduction", default=None)
    a_tax_deduction: Decimal | None = Alias(load="ataxdeduction", default=None)
    business_turnover: Decimal | None = Alias(load="businessturnover", default=None)
    catchsale_factory_income: Decimal | None = Alias(
        load="catchsalefactoryincome", default=None
    )
    catchsale_market_income: Decimal | None = Alias(
        load="catchsalemarketincome", default=None
    )
    goods_consumption: Decimal | None = Alias(load="goodsconsumption", default=None)
    operating_costs_catchsale: Decimal | None = Alias(
        load="operatingcostscatchsale", default=None
    )
    operating_expenses_own_company: Decimal | None = Alias(
        load="operatingexpensesowncompany", default=None
    )
    tax_depreciation: Decimal | None = Alias(load="taxdepreciation", default=None)
    business_interests: Decimal | None = Alias(load="businessinterests", default=None)
    business_interest_income: Decimal | None = Alias(
        load="businessinterestincome", default=None
    )
    business_interest_deduction: Decimal | None = Alias(
        load="businessinterestdeduction", default=None
    )
    extraordinary_postings: Decimal | None = Alias(
        load="extraordinarypostings", default=None
    )
    extraordinary_income: Decimal | None = Alias(
        load="extraordinaryincome", default=None
    )
    extraordinary_deduction: Decimal | None = Alias(
        load="extraordinarydeduction", default=None
    )
    share_business_amount: Decimal | None = Alias(
        load="sharebusinessamount", default=None
    )

    _cvr_relations: List[EskatAdvanceTaxRegistrationCvrItem] | None = None

    @property
    def cvr_relations(self) -> List[EskatAdvanceTaxRegistrationCvrItem]:
        return self._cvr_relations or []

    @property
    def company_list(self) -> str:
        return ", ".join([f"{item.cvr} {item.cvr_name}" for item in self.cvr_relations])

    @property
    def valid_date(self):
        return self._valid_date.replace(tzinfo=get_current_timezone())

    @property
    def registration_date(self):
        return self._registration_date.replace(tzinfo=get_current_timezone())

    @property
    def turnover(self) -> Decimal | None:
        zero = Decimal(0)
        if (
            self.business_turnover is None and self.catchsale_market_income is None
        ):  # pragma: no branch
            return None  # pragma: no cover
        return (self.business_turnover or zero) + (self.catchsale_market_income or zero)

    @property
    def municipality_name_capitalized(self):
        return self.municipality_name.capitalize()

    @classmethod
    def get_extra_keys(cls) -> List[str]:
        return super().get_extra_keys() + [
            "valid_date",
            "registration_date",
            "turnover",
            "company_list",
            "municipality_name_capitalized",
            "address_lines",
        ]

    @classmethod
    def get_omit_keys(cls) -> List[str]:
        return ["_valid_date", "_registration_date", "_cvr_relations"]

    def to_dict(self, base: bool = False, *args, **kwargs):
        data = super().to_dict(base, *args, **kwargs)
        delete_keys = [
            key
            for key, value in data.items()
            if value == Decimal(0) and type(value) is Decimal
        ]
        for key in delete_keys:  # pragma: no cover
            data[key] = None  # pragma: no cover
        if data.get("old_debt") is None:
            data["old_debt"] = Decimal("0.00")
        return data

    @property
    def address_lines(self) -> str | None:  # pragma: no cover
        if self.full_address:
            return "\n".join(re.split(r", (?=\d{4})", self.full_address))
        return None


class DafoResponse(DataClass):
    @property
    def id(self) -> str:
        raise NotImplementedError  # pragma: no cover


class DafoPerson(DafoResponse):
    cpr: str = Alias(load="cprNummer")
    first_name: str = Alias(load="fornavn")
    last_name: str = Alias(load="efternavn")
    country_code: str = Alias(load="landekode")
    address: str | None = Alias(load="adresse", default=None)
    post_code: int | None = Alias(load="postnummer", default=None)
    city: str | None = Alias(load="bynavn", default=None)
    municipality_code: int | None = Alias(load="myndighedskode", default=None)
    municipality_name: str | None = Alias(load="kommune", default=None)

    @property
    def id(self) -> str:
        return self.cpr

    def __post_init__(self):
        if self.municipality_name:
            self.municipality_name = self.municipality_name.capitalize()

    @classmethod
    def get_extra_keys(cls) -> List[str]:
        return ["full_name", "address_lines"]

    @property
    def full_name(self) -> str:
        return " ".join(filter(None, [self.first_name, self.last_name]))

    @property
    def address_lines(self) -> str | None:
        if self.address:
            return "\n".join([self.address, f"{self.post_code}  {self.city}"])
        return None


class DafoCompany(DafoResponse):
    cvr: str = Alias(load="cvrNummer")
    name: str | None = Alias(load="navn", default=None)
    address: str | None = Alias(load="adresse", default=None)
    post_code: int | None = Alias(load="postnummer", default=None)
    post_box: int | None = Alias(load="postboks", default=None)
    city: str | None = Alias(load="bynavn", default=None)
    municipality_code: int | None = Alias(load="myndighedskode", default=None)
    municipality_name: str | None = Alias(load="kommune", default=None)
    country_code: str | None = Alias(load="landekode", default=None)

    @property
    def id(self) -> str:
        return self.cvr

    def __post_init__(self):
        if self.municipality_name:
            self.municipality_name = self.municipality_name.capitalize()
