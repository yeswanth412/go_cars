import httpx
import uuid
from datetime import datetime, timedelta, timezone

BASE_URL = "http://127.0.0.1:8000"

def test_live_journey():
    print("--- 1. Register & Authenticate Customer ---")
    email = f"journey_{uuid.uuid4().hex[:8]}@example.com"
    reg_payload = {
        "email": email,
        "first_name": "Arun",
        "last_name": "Kumar",
        "phone": f"+91{uuid.uuid4().int % 10000000000:010d}",
        "password": "Password123!",
        "role": "CUSTOMER"
    }
    reg_res = httpx.post(f"{BASE_URL}/api/v1/auth/register", json=reg_payload)
    assert reg_res.status_code == 201, f"Reg failed: {reg_res.text}"
    print(f"Registered customer: {email}")

    # Login
    login_res = httpx.post(f"{BASE_URL}/api/v1/auth/login", json={"email": email, "password": "Password123!"})
    assert login_res.status_code == 200, f"Login failed: {login_res.text}"
    token = login_res.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    print("Authenticated successfully, received JWT.")

    print("\n--- 2. Car Details & Discovery ---")
    cars_res = httpx.get(f"{BASE_URL}/api/v1/cars?limit=1", headers=headers)
    assert cars_res.status_code == 200
    cars = cars_res.json()["items"]
    assert len(cars) > 0, "No cars found"
    car = cars[0]
    car_id = car["id"]
    print(f"Selected Car: {car['make']} {car['model']} (ID: {car_id}) stationed in {car['location_city']}")

    print("\n--- 3. Calculate Authoritative Quote ---")
    now = datetime.now(timezone.utc)
    offset = 50 + (uuid.uuid4().int % 200)
    start_time = (now + timedelta(days=offset)).isoformat()
    end_time = (now + timedelta(days=offset + 2)).isoformat()
    quote_payload = {
        "car_id": car_id,
        "booking_type": "SELF_DRIVE",
        "start_time": start_time,
        "end_time": end_time
    }
    quote_res = httpx.post(f"{BASE_URL}/api/v1/pricing/quote", json=quote_payload, headers=headers)
    assert quote_res.status_code == 200, f"Quote failed: {quote_res.text}"
    quote = quote_res.json()
    obligation = quote["customer_obligation_amount"]
    print(f"Server Quote Breakdown:")
    print(f"  Base Rental: ₹{quote['base_rental_amount']}")
    print(f"  Platform Fee: ₹{quote['platform_fee']}")
    print(f"  Security Deposit: ₹{quote['security_deposit_amount']}")
    print(f"  Total Obligation: ₹{obligation}")

    print("\n--- 4. Confirm & Create Authoritative Booking ---")
    booking_payload = {
        "car_id": car_id,
        "booking_type": "SELF_DRIVE",
        "start_time": start_time,
        "end_time": end_time,
        "pickup_location": f"{car['location_city']} Hub",
        "payment_option": "FULL_100"
    }
    book_res = httpx.post(f"{BASE_URL}/api/v1/bookings", json=booking_payload, headers=headers)
    assert book_res.status_code == 201, f"Booking creation failed: {book_res.text}"
    booking = book_res.json()
    booking_id = booking["id"]
    print(f"Booking Created Successfully: #{booking_id}")
    print(f"  Status: {booking['status']}")
    print(f"  Payment Stage: {booking['payment_stage']}")
    print(f"  Amount Due: ₹{booking['amount_due']}")
    assert booking["status"] == "PENDING"
    assert booking["payment_stage"] == "UNPAID"

    print("\n--- 5. Initiate Customer Payment ---")
    init_payload = {
        "booking_id": booking_id,
        "payment_stage": "FULL_100",
        "payment_gateway": "MOCK",
        "idempotency_key": f"live_init_{uuid.uuid4().hex[:12]}"
    }
    init_res = httpx.post(f"{BASE_URL}/api/v1/payments/initiate", json=init_payload, headers=headers)
    assert init_res.status_code == 201, f"Payment initiate failed: {init_res.text}"
    payment = init_res.json()
    payment_id = payment["id"]
    print(f"Payment Intent Initiated: #{payment_id}")
    print(f"  Gateway Order ID: {payment['gateway_order_id']}")
    print(f"  Payable Amount: ₹{payment['amount']}")
    print(f"  Status: {payment['status']}")
    assert payment["status"] == "PENDING"

    print("\n--- 6. Confirm Gateway Payment Capture ---")
    gw_payment_id = f"live_mock_gw_{uuid.uuid4().hex[:8]}"
    confirm_payload = {
        "payment_id": payment_id,
        "gateway_payment_id": gw_payment_id
    }
    confirm_res = httpx.post(f"{BASE_URL}/api/v1/payments/confirm", json=confirm_payload, headers=headers)
    assert confirm_res.status_code == 200, f"Payment confirm failed: {confirm_res.text}"
    confirmed = confirm_res.json()
    print(f"Payment Successfully Confirmed: #{confirmed['id']}")
    print(f"  Gateway Payment ID: {confirmed['gateway_payment_id']}")
    print(f"  Status: {confirmed['status']}")
    assert confirmed["status"] == "SUCCESSFUL"

    print("\n--- 7. Verify Confirmed Booking Details ---")
    get_bk_res = httpx.get(f"{BASE_URL}/api/v1/bookings/{booking_id}", headers=headers)
    assert get_bk_res.status_code == 200, f"Get booking failed: {get_bk_res.text}"
    final_booking = get_bk_res.json()
    print(f"Final Booking State:")
    print(f"  Status: {final_booking['status']}")
    print(f"  Payment Stage: {final_booking['payment_stage']}")
    print(f"  Customer Obligation: ₹{final_booking['customer_obligation_amount']}")
    print(f"  Amount Paid: ₹{final_booking['amount_paid']}")
    print(f"  Amount Due: ₹{final_booking['amount_due']}")
    assert final_booking["status"] == "CONFIRMED"
    assert final_booking["payment_stage"] == "FULLY_PAID"
    assert float(final_booking["amount_due"]) == 0.0
    assert float(final_booking["amount_paid"]) == float(obligation)

    print("\n--- 8. Operational Trip Start (CONFIRMED -> IN_PROGRESS) ---")
    start_res = httpx.post(f"{BASE_URL}/api/v1/trips/{booking_id}/start", headers=headers)
    assert start_res.status_code == 200, f"Trip start failed: {start_res.text}"
    in_progress_booking = start_res.json()
    print(f"Trip Started Successfully:")
    print(f"  Status: {in_progress_booking['status']}")
    print(f"  Amount Due: ₹{in_progress_booking['amount_due']}")
    assert in_progress_booking["status"] == "IN_PROGRESS"
    assert float(in_progress_booking["amount_due"]) == 0.0

    print("\n--- 9. Operational Trip Completion (IN_PROGRESS -> COMPLETED) ---")
    complete_res = httpx.post(f"{BASE_URL}/api/v1/trips/{booking_id}/complete", headers=headers)
    assert complete_res.status_code == 200, f"Trip complete failed: {complete_res.text}"
    completed_booking = complete_res.json()
    print(f"Trip Completed Successfully:")
    print(f"  Status: {completed_booking['status']}")
    print(f"  Amount Due: ₹{completed_booking['amount_due']}")
    assert completed_booking["status"] == "COMPLETED"
    assert float(completed_booking["amount_due"]) == 0.0

    print("\n🎉 ALL MILESTONE 4E LIVE JOURNEY CHECKS PASSED SUCCESSFULLY!")

if __name__ == "__main__":
    test_live_journey()

