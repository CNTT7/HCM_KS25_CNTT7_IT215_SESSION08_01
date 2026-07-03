from datetime import date
from enum import Enum
from typing import List, Optional
from fastapi import FastAPI, HTTPException, Query, status
from pydantic import BaseModel, Field, field_validator

app = FastAPI(title="Logistics Partner & Shipment Management API")

# --- 1. ENUMS & ENUM VALIDATORS ---
class CarrierStatus(str, Enum):
    ACTIVE = "ACTIVE"
    INACTIVE = "INACTIVE"
    SUSPENDED = "SUSPENDED"

class ShiftEnum(str, Enum):
    MORNING = "MORNING"
    AFTERNOON = "AFTERNOON"
    NIGHT = "NIGHT"

# --- 2. DATA SCHEMAS (PYDANTIC MODELS) ---
class CarrierCreate(BaseModel):
    code: str = Field(..., description="Unique carrier code")
    name: str = Field(..., min_length=3, description="Carrier name (min 3 chars)")
    max_weight_capacity: int = Field(..., gt=0, description="Max capacity in kg")
    status: CarrierStatus

    @field_validator("name")
    @classmethod
    def name_must_not_be_empty(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("Name cannot be empty or blank spaces")
        return v.strip()

class CarrierResponse(BaseModel):
    id: int
    code: str
    name: str
    max_weight_capacity: int
    status: CarrierStatus

class ShipmentCreate(BaseModel):
    carrier_id: int
    order_reference: str
    total_weight: int = Field(..., gt=0, description="Total shipment weight must be > 0")
    dispatch_date: date
    shift: ShiftEnum

class ShipmentResponse(BaseModel):
    id: int
    carrier_id: int
    order_reference: str
    total_weight: int
    dispatch_date: date
    shift: ShiftEnum

# --- 3. IN-MEMORY DATASTORE (DATA MẪU) ---
carriers_db = [
    {"id": 1, "code": "GHN", "name": "Giao Hang Nhanh", "max_weight_capacity": 5000, "status": CarrierStatus.ACTIVE},
    {"id": 2, "code": "GHTK", "name": "Giao Hang Tiet Kiem", "max_weight_capacity": 3000, "status": CarrierStatus.ACTIVE},
    {"id": 3, "code": "VTP", "name": "Viettel Post", "max_weight_capacity": 10000, "status": CarrierStatus.SUSPENDED}
]

shipments_db = [
    {
        "id": 1,
        "carrier_id": 1,
        "order_reference": "ORD-2026-001",
        "total_weight": 4200,
        "dispatch_date": date(2026, 7, 1),
        "shift": ShiftEnum.MORNING
    }
]

carrier_id_counter = 4
shipment_id_counter = 2

# --- 4. CARRIER ENDPOINTS (CRUD + SEARCH) ---

@app.post("/carriers", response_model=CarrierResponse, status_code=status.HTTP_201_CREATED)
def create_carrier(carrier_in: CarrierCreate):
    global carrier_id_counter
    # Quy tắc: code phải mang giá trị duy nhất (unique)
    for c in carriers_db:
        if c["code"].upper() == carrier_in.code.upper():
            raise HTTPException(status_code=400, detail=f"Carrier code '{carrier_in.code}' already exists.")
    
    new_carrier = {
        "id": carrier_id_counter,
        "code": carrier_in.code.upper(),
        "name": carrier_in.name,
        "max_weight_capacity": carrier_in.max_weight_capacity,
        "status": carrier_in.status
    }
    carriers_db.append(new_carrier)
    carrier_id_counter += 1
    return new_carrier

@app.get("/carriers", response_model=List[CarrierResponse])
def get_carriers(
    keyword: Optional[str] = Query(None, description="Tìm kiếm theo code hoặc name (không phân biệt hoa/thường)"),
    status: Optional[CarrierStatus] = Query(None, description="Lọc theo trạng thái hoạt động"),
    min_weight: Optional[int] = Query(None, description="Lọc năng lực vận chuyển tối đa lớn hơn hoặc bằng mức này")
):
    results = carriers_db
    
    if keyword:
        keyword_lower = keyword.lower()
        results = [
            c for c in results 
            if keyword_lower in c["name"].lower() or keyword_lower in c["code"].lower()
        ]
        
    if status:
        results = [c for c in results if c["status"] == status]
        
    if min_weight is not None:
        results = [c for c in results if c["max_weight_capacity"] >= min_weight]
        
    return results

@app.get("/carriers/{carrier_id}", response_model=CarrierResponse)
def get_carrier_by_id(carrier_id: int):
    for c in carriers_db:
        if c["id"] == carrier_id:
            return c
    raise HTTPException(status_code=404, detail="Carrier not found")

@app.put("/carriers/{carrier_id}", response_model=CarrierResponse)
def update_carrier(carrier_id: int, carrier_in: CarrierCreate):
    for c in carriers_db:
        if c["id"] == carrier_id:
            # Kiểm tra trùng code với thằng khác nếu thay đổi code
            for other in carriers_db:
                if other["id"] != carrier_id and other["code"].upper() == carrier_in.code.upper():
                    raise HTTPException(status_code=400, detail=f"Carrier code '{carrier_in.code}' already taken.")
            
            c["code"] = carrier_in.code.upper()
            c["name"] = carrier_in.name
            c["max_weight_capacity"] = carrier_in.max_weight_capacity
            c["status"] = carrier_in.status
            return c
            
    raise HTTPException(status_code=404, detail="Carrier not found")

@app.delete("/carriers/{carrier_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_carrier(carrier_id: int):
    global carriers_db
    for idx, c in enumerate(carriers_db):
        if c["id"] == carrier_id:
            del carriers_db[idx]
            return
    raise HTTPException(status_code=404, detail="Carrier not found")


# --- 5. SHIPMENT ENDPOINTS (WITH BUSINESS RULES) ---

@app.post("/shipments", response_model=ShipmentResponse, status_code=status.HTTP_201_CREATED)
def create_shipment(shipment_in: ShipmentCreate):
    global shipment_id_counter
    
    # 1. Kiểm tra carrier_id truyền lên phải tồn tại
    target_carrier = None
    for c in carriers_db:
        if c["id"] == shipment_in.carrier_id:
            target_carrier = c
            break
            
    if not target_carrier:
        raise HTTPException(status_code=400, detail="Carrier ID does not exist.")
        
    # 2. Đối tác vận chuyển được chọn phải có status = "ACTIVE"
    if target_carrier["status"] != CarrierStatus.ACTIVE:
        raise HTTPException(
            status_code=400, 
            detail=f"Cannot assign shipment. Carrier is currently {target_carrier['status']}."
        )
        
    # 3. Khối lượng không được vượt quá năng lực vận chuyển tối đa
    if shipment_in.total_weight > target_carrier["max_weight_capacity"]:
        raise HTTPException(
            status_code=400, 
            detail=f"Total weight ({shipment_in.total_weight}kg) exceeds carrier max capacity ({target_carrier['max_weight_capacity']}kg)."
        )
        
    # 4. Kiểm tra trùng lịch điều phối (Cùng ngày + Cùng ca làm việc của đối tác đó)
    for s in shipments_db:
        if (
            s["carrier_id"] == shipment_in.carrier_id and 
            s["dispatch_date"] == shipment_in.dispatch_date and 
            s["shift"] == shipment_in.shift
        ) or (
            # Đảm bảo mã đơn reference không bị trùng lặp nếu cần (Tùy chọn thêm để logic chặt chẽ)
            s["order_reference"] == shipment_in.order_reference
        ):
            if s["order_reference"] == shipment_in.order_reference:
                raise HTTPException(status_code=400, detail="Order reference already dispatched.")
                
            raise HTTPException(
                status_code=400, 
                detail=f"Schedule conflict: Carrier already scheduled for shift {shipment_in.shift} on {shipment_in.dispatch_date}."
            )

    # Nếu pass toàn bộ các điều kiện -> Tiến hành tạo mới
    new_shipment = {
        "id": shipment_id_counter,
        "carrier_id": shipment_in.carrier_id,
        "order_reference": shipment_in.order_reference,
        "total_weight": shipment_in.total_weight,
        "dispatch_date": shipment_in.dispatch_date,
        "shift": shipment_in.shift
    }
    shipments_db.append(new_shipment)
    shipment_id_counter += 1
    return new_shipment

@app.get("/shipments", response_model=List[ShipmentResponse])
def get_shipments():
    return shipments_db