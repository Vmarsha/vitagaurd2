from pydantic import BaseModel, Field
from typing import List, Optional


class PatientCreate(BaseModel):
    patient_id: str
    name: str
    age: int = Field(ge=1, le=120)
    gender: Optional[str] = None
    ward: Optional[str] = None
    room: Optional[str] = None
    device_id: Optional[str] = None


class PatientOut(BaseModel):
    patient_id: str
    name: str
    age: int
    gender: Optional[str] = None
    ward: Optional[str] = None
    room: Optional[str] = None
    device_id: Optional[str] = None
    created_at: str


class VitalsInput(BaseModel):
    patient_id: Optional[str] = None
    age: int = Field(ge=1, le=120)
    heart_rate: float = Field(ge=0, le=300)
    spo2: float = Field(ge=0, le=100)
    temperature: float = Field(ge=70, le=115)  # Fahrenheit
    respiratory_rate: float = Field(ge=0, le=80)
    blood_pressure_systolic: float = Field(ge=0, le=300)
    blood_pressure_diastolic: float = Field(ge=0, le=200)
    source: str = "manual"
    device_id: Optional[str] = None
    ecg_raw: Optional[int] = None
    fall_detected: bool = False
    doctor_name: Optional[str] = None
    doctor_email: Optional[str] = None


class PredictionOut(BaseModel):
    reading_id: int
    condition: str
    risk_level: str
    doctor_name: str
    department: str
    doctor_contact: str
    doctor_email: str
    clinical_reasoning: Optional[str] = None
    model_confidence: Optional[float] = None
    news2: Optional[dict] = None


class HardwarePayload(BaseModel):
    """ESP32 payload. A missing sensor value may be sent as null (preferred)
    or as -1 (older firmware); both are treated as 'not measured'."""
    device_id: str
    patient_id: Optional[str] = None
    heart_rate: Optional[float] = None
    spo2: Optional[float] = None
    temperature: Optional[float] = None      # Celsius from DS18B20
    temperature_unit: str = "C"              # "C" or "F"
    ecg_raw: Optional[int] = None
    ecg_leads_off: bool = False
    # Batch of raw AD8232 samples collected since the previous POST (0-4095)
    ecg_samples: Optional[List[int]] = Field(default=None, max_length=2000)
    ecg_sample_rate: int = 250
    wifi_rssi: Optional[int] = None          # dBm, from WiFi.RSSI()
    fall_detected: bool = False
