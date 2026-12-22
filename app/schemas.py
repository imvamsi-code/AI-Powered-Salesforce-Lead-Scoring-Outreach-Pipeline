from pydantic import BaseModel, ConfigDict, Field


class SalesforceLead(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, allow_inf_nan=False)
    Id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,80}$")
    Company: str = Field(min_length=1, max_length=255)
    LastName: str = Field(min_length=1)
    FirstName: str | None = None
    Email: str | None = None
    Title: str | None = None
    LeadSource: str | None = None
    Status: str | None = None
    AnnualRevenue: float | None = Field(None, ge=0)
    Industry: str | None = None
    NumberOfEmployees: int | None = Field(None, ge=0)
    WebsiteVisits__c: int | None = Field(None, ge=0)
    EmailOpens__c: int | None = Field(None, ge=0)


class EmailDraft(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    subject: str = Field(min_length=1, max_length=200)
    body: str = Field(min_length=1, max_length=4000)
