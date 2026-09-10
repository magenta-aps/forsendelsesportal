import dataclasses
from datetime import datetime
from decimal import Decimal
from enum import Enum
from typing import Any, Dict, Iterable, List

from dataclass_wizard import Alias, DataclassWizard


class DataClass(DataclassWizard):

    @classmethod
    def get_bare_keys(cls):
        return [field.name for field in dataclasses.fields(cls)]

    @classmethod
    def get_keys(cls):
        return cls.get_bare_keys() + cls.get_extra_keys()

    @classmethod
    def get_extra_keys(cls) -> List[str]:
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
        return data


class DataClient:
    def fetch(self, id: str, **kwargs) -> Iterable[DataClass]:
        raise NotImplementedError  # pragma: no cover


class EskatReportType(Enum):
    F1 = "F1"
    F4 = "F4"
    F10 = "F10"


class EskatTaxScope(Enum):
    FULL = "FULL"
    LIM = "LIM"


class EskatResponse(DataClass):
    cpr: str
    tax_year: int = Alias(load="taxYear")

    @classmethod
    def get_extra_keys(cls) -> List[str]:
        return ["tax_year_minus_1", "tax_year_minus_2"]

    @property
    def tax_year_minus_1(self) -> int | None:
        if self.tax_year is None:
            return None
        return self.tax_year - 1

    @property
    def tax_year_minus_2(self) -> int | None:
        if self.tax_year is None:
            return None
        return self.tax_year - 2

    # @staticmethod
    # def get_latest_registration_date(
    #     reports: "Iterable[EskatResponse]",
    # ) -> datetime | None:
    #     return max(
    #         filter(
    #             None,
    #             [getattr(report, "registration_date", None) for report in reports],
    #         )
    #     )


class EskatPerson(EskatResponse):
    postcode: str = Alias(load="postcode")
    cpr_number: str = Alias(load="cprNumber")
    full_name: str = Alias(load="fullName")
    full_address: str = Alias(load="fullAddress")
    municipality_code: str = Alias(load="municipalityCode")
    pin_code: str = Alias(load="pinCode")
    tax_scope: EskatTaxScope = Alias(load="taxScope")


class EskatReportF4(EskatResponse):
    personal_deduction: Decimal = Alias(load="personalDeduction")
    use_deduction: Decimal = Alias(load="useDeduction")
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
    free_card_amount: Decimal = Alias(load="freeCardAmount")
    tax_percent: int = Alias(load="taxPercent")
    catchsale_percent: int = Alias(load="catchSalePercent")
    sent_to_employer: bool = Alias(load="sentToEmployer")
    valid_date: datetime = Alias(load="validDate")
    registration_date: datetime = Alias(load="regDate")

    @classmethod
    def get_extra_keys(cls) -> List[str]:
        return super().get_extra_keys() + ["deduction_per_2_weeks"]

    @property
    def deduction_per_2_weeks(self) -> Decimal | None:
        if self.deduction_per_week is None:
            return None
        return 2 * self.deduction_per_week


class EskatReportF1(EskatResponse):
    expect_a_income: bool = Alias(load="expectAIncome")
    capital_income: Decimal = Alias(load="capitalIncome")
    education_support: Decimal = Alias(load="educationSupport")
    care_fee: Decimal = Alias(load="careFee")
    care_fee_deduction: Decimal = Alias(load="careFeeDeduction")
    other_b_income: Decimal = Alias(load="otherBIncome")
    capital_debt_interest: Decimal = Alias(load="capitalDebtInterest")
    bsu_debt_interest: Decimal = Alias(load="bsuDebtInterest")
    union_dues: Decimal = Alias(load="unionDues")
    pension_contribution: Decimal = Alias(load="pensionContribution")
    other_deduction: Decimal = Alias(load="otherDeduction")
    business_turnover: Decimal = Alias(load="businessTurnover")
    catchsale_factory: Decimal = Alias(load="catchsaleFactory")
    catchsale_market: Decimal = Alias(load="catchsaleMarket")
    catchsale_costs: Decimal = Alias(load="catchsaleCosts")
    goods_consumption: Decimal = Alias(load="goodsConsumption")
    operating_costs: Decimal = Alias(load="operatingCosts")
    tax_depreciation: Decimal = Alias(load="taxDepreciation")
    esu_debt_interest: Decimal = Alias(load="esuDebtInterest")
    business_interest_income: Decimal = Alias(load="businessInterestIncome")
    business_interest_deduction: Decimal = Alias(load="businessInterestDeduction")
    extraordinary_income: Decimal = Alias(load="extraordinaryIncome")
    extraordinary_deduction: Decimal = Alias(load="extraordinaryDeduction")
    old_debt: Decimal = Alias(load="oldDebt")
    old_debt_plus_interest: Decimal = Alias(load="oldDebtPlusInterest")


class DafoResponse(DataClass):
    @property
    def id(self) -> str:
        raise NotImplementedError  # pragma: no cover


class DafoPerson(DafoResponse):
    cpr: str = Alias(load="cprNummer")
    first_name: str = Alias(load="fornavn")
    last_name: str = Alias(load="efternavn")
    address: str = Alias(load="adresse")
    post_code: int = Alias(load="postnummer")
    city: str = Alias(load="bynavn")
    municipality_code: int = Alias(load="myndighedskode")
    municipality_name: str = Alias(load="kommune")
    country_code: str = Alias(load="landekode")

    @property
    def id(self) -> str:
        return self.cpr

    def __post_init__(self):
        if self.municipality_name:
            self.municipality_name = self.municipality_name.capitalize()

    @classmethod
    def get_extra_keys(cls) -> List[str]:
        return ["full_name"]

    @property
    def full_name(self) -> str:
        return " ".join(filter(None, [self.first_name, self.last_name]))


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
