"""Interviewer availability and slot schemas."""

from datetime import date, datetime, time
from typing import Optional

from pydantic import BaseModel, Field, field_validator, model_validator

from app.models.enums import AvailabilityType, SlotStatus

ALLOWED_DURATIONS = {30, 45, 60}


class AvailabilityCreate(BaseModel):
    availability_type: AvailabilityType
    specific_date: Optional[date] = None
    day_of_week: Optional[int] = Field(default=None, ge=0, le=6)
    start_time: time
    end_time: time
    duration_minutes: int = 45
    buffer_minutes: int = Field(default=0, ge=0, le=30)
    effective_from: Optional[date] = None
    effective_until: Optional[date] = None
    generate_days_ahead: int = Field(default=14, ge=1, le=60)

    @field_validator("duration_minutes")
    @classmethod
    def validate_duration(cls, v: int) -> int:
        if v not in ALLOWED_DURATIONS:
            raise ValueError("duration_minutes must be 30, 45, or 60")
        return v

    @model_validator(mode="after")
    def validate_fields(self) -> "AvailabilityCreate":
        if self.end_time <= self.start_time:
            raise ValueError("end_time must be strictly after start_time")
        total_minutes = (
            (self.end_time.hour * 60 + self.end_time.minute)
            - (self.start_time.hour * 60 + self.start_time.minute)
        )
        if total_minutes < self.duration_minutes:
            raise ValueError(
                f"Availability window ({total_minutes} min) must be at least duration_minutes ({self.duration_minutes} min)"
            )
        if self.availability_type == AvailabilityType.ONE_TIME:
            if self.specific_date is None:
                raise ValueError("specific_date is required for one_time availability")
            self.day_of_week = None
        else:
            if self.day_of_week is None:
                raise ValueError("day_of_week (0=Mon..6=Sun) is required for recurring availability")
            self.specific_date = None
            if (
                self.effective_from
                and self.effective_until
                and self.effective_until < self.effective_from
            ):
                raise ValueError("effective_until cannot be before effective_from")
        return self


class AvailabilityUpdate(BaseModel):
    specific_date: Optional[date] = None
    day_of_week: Optional[int] = Field(default=None, ge=0, le=6)
    start_time: Optional[time] = None
    end_time: Optional[time] = None
    duration_minutes: Optional[int] = None
    buffer_minutes: Optional[int] = Field(default=None, ge=0, le=30)
    effective_from: Optional[date] = None
    effective_until: Optional[date] = None
    is_active: Optional[bool] = None

    @field_validator("duration_minutes")
    @classmethod
    def validate_duration(cls, v: Optional[int]) -> Optional[int]:
        if v is not None and v not in ALLOWED_DURATIONS:
            raise ValueError("duration_minutes must be 30, 45, or 60")
        return v


class AvailabilityOut(BaseModel):
    id: int
    interviewer_id: int
    availability_type: AvailabilityType
    specific_date: Optional[date] = None
    day_of_week: Optional[int] = None
    day_name: Optional[str] = None
    start_time: time
    end_time: time
    duration_minutes: int
    buffer_minutes: int
    effective_from: Optional[date] = None
    effective_until: Optional[date] = None
    is_active: bool
    slot_count: int = 0
    created_at_ist: Optional[str] = None

    model_config = {"from_attributes": True}


class SlotOut(BaseModel):
    id: int
    interviewer_id: int
    interviewer_name: Optional[str] = None
    availability_id: Optional[int] = None
    start_at_utc: datetime
    end_at_utc: datetime
    start_at_ist: str
    end_at_ist: str
    date_ist: str
    time_range_ist: str
    duration_minutes: int
    status: SlotStatus
    block_reason: Optional[str] = None

    model_config = {"from_attributes": True}


class SlotGenerateRequest(BaseModel):
    days_ahead: int = Field(default=14, ge=1, le=60)


class BlockSlotRequest(BaseModel):
    slot_id: Optional[int] = None
    start_at_utc: Optional[datetime] = None
    end_at_utc: Optional[datetime] = None
    reason: str = Field(default="Unavailable due to another meeting", max_length=255)

    @model_validator(mode="after")
    def validate_target(self) -> "BlockSlotRequest":
        if self.slot_id is None and (self.start_at_utc is None or self.end_at_utc is None):
            raise ValueError("Provide either slot_id or both start_at_utc and end_at_utc")
        if self.start_at_utc and self.end_at_utc and self.end_at_utc <= self.start_at_utc:
            raise ValueError("end_at_utc must be strictly after start_at_utc")
        return self
