import re
from pydantic import BaseModel, Field, model_validator
from typing import List, Dict, Any, Optional

class VariableItem(BaseModel):
    name: str = Field(description="EXACT KEY 'name': Variable column or parameter name")
    value: float = Field(default=50.0, description="Current parameter value")
    min: float = Field(default=0.0, description="Minimum parameter bound")
    max: float = Field(default=100.0, description="Maximum parameter bound")
    unit: str = Field(default="", description="Currency or measurement unit (e.g. $, %)")

class OutlierItem(BaseModel):
    row: int = Field(default=1, description="EXACT KEY 'row': Table row number")
    page: int = Field(default=1, description="EXACT KEY 'page': Source page number as an integer")
    description: str = Field(description="EXACT KEY 'description': Why this row or value is anomalous")
    column: Optional[str] = Field(default=None, description="Column name")
    value: Optional[Any] = Field(default=None, description="Anomalous cell value")

    @model_validator(mode="before")
    @classmethod
    def coerce_integers(cls, values: Any) -> Any:
        if isinstance(values, dict):
            for key in ["row", "page"]:
                if key in values and values[key] is not None:
                    digits = re.sub(r"[^\d]", "", str(values[key]))
                    values[key] = int(digits) if digits else 1
            if not values.get("row") and values.get("row_index"):
                values["row"] = values["row_index"]
            if not values.get("description") and (values.get("explanation") or values.get("reason")):
                values["description"] = values.get("explanation") or values.get("reason")
        return values

class SpreadsheetAnalyticsSchema(BaseModel):
    variables: List[VariableItem] = Field(default_factory=list, description="Extracted numeric columns")
    outliers: List[OutlierItem] = Field(default_factory=list, description="Detected statistical outliers")
    total_outliers: int = Field(default=0, description="Total outlier count across all numeric columns")
    target_metric: str = Field(default="", description="Primary continuous metric")
    baseline_total: float = Field(default=0.0, description="Sum of target metric")
    row_meta: Dict[str, Any] = Field(default_factory=dict, description="Row ingestion metadata and caps")
    trend: List[Dict[str, Any]] = Field(default_factory=list, description="Computed trend series points")
    trend_type: str = Field(default="row_order", description="'date', 'category', 'row_order', or 'unclear'")
    trend_label: str = Field(default="Row Order (Sequential)", description="Human-readable trend series grouping description")
