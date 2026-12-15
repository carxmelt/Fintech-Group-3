import json
import time
from gpiozero import DigitalInputDevice
from web3 import Web3

# ==========================================
# 1. SETTINGS (Update these 3 values!)
# ==========================================
GANACHE_URL = "http://192.168.1.100:7545"  # Replace with your laptop's Wi-Fi IPv4 + :7545
CONTRACT_ADDRESS = "0xYourContractAddressHere"
ORACLE_PRIVATE_KEY = "0xYourGanacheOraclePrivateKeyHere"

# Sensor & Calibration Settings
HALL_PIN = 17               # GPIO 17 (Physical Pin 11)
TIPS_PER_100MM = 100        # Calibration: 100 tips per 100 mm = 1 mm per tip
OBSERVATION_SECONDS = 60    # How long the Pi measures rain before settling (60s for demo)

# Minimal ABI: only the single function the Pi calls on your Vyper contract
CONTRACT_ABI = json.loads("""
[
    {
        "name": "submit_weather_data",
        "type": "function",
        "stateMutability": "nonpayable",
        "inputs": [
            {"name": "_rainfall_mm", "type": "uint256"},
            {"name": "_duration_mins", "type": "uint256"}
        ],
        "outputs": []
    }
]
""")


# ==========================================
# 2. MEASURE RAINFALL & DURATION (HALL SENSOR)
# ==========================================
def collect_weather_data():
    sensor = DigitalInputDevice(HALL_PIN, pull_up=True, bounce_time=0.25)

    tips = 0
    first_tip_time = None
    last_tip_time = None

    def on_tip():
        nonlocal tips, first_tip_time, last_tip_time
        now = time.time()
        tips += 1
        if first_tip_time is None:
            first_tip_time = now
        last_tip_time = now

        mm_so_far = (tips * 100) / TIPS_PER_100MM
        print(f"Tip #{tips} -> Total Rainfall: {mm_so_far:.1f} mm")

    sensor.when_activated = on_tip

    print(f"Listening for rain tips for {OBSERVATION_SECONDS} seconds...")
    start_time = time.time()
    while time.time() - start_time < OBSERVATION_SECONDS:
        time.sleep(0.1)

    sensor.close()

    # Calculate integer values required by Vyper uint256
    rainfall_mm = round((tips * 100) / TIPS_PER_100MM)

    if tips > 1 and first_tip_time is not None and last_tip_time is not None:
        duration_mins = max(1, round((last_tip_time - first_tip_time) / 60))
    else:
        duration_mins = 0

    return rainfall_mm, duration_mins


# ==========================================
# 3. SEND DATA TO VYPER CONTRACT ON GANACHE
# ==========================================
def send_to_blockchain(rainfall_mm, duration_mins):
    w3 = Web3(Web3.HTTPProvider(GANACHE_URL))
    if not w3.is_connected():
        print("ERROR: Could not connect to Ganache! Check laptop IP and Ganache Server settings.")
        return

    oracle_account = w3.eth.account.from_key(ORACLE_PRIVATE_KEY)
    contract = w3.eth.contract(address=CONTRACT_ADDRESS, abi=CONTRACT_ABI)

    print(f"\nSending to blockchain -> Rainfall: {rainfall_mm} mm | Duration: {duration_mins} mins")

    # Build, sign, and send the transaction
    tx = contract.functions.submit_weather_data(rainfall_mm, duration_mins).build_transaction({
        "from": oracle_account.address,
        "nonce": w3.eth.get_transaction_count(oracle_account.address),
        "gas": 300000,
        "gasPrice": w3.eth.gas_price,
    })

    signed_tx = w3.eth.account.sign_transaction(tx, private_key=ORACLE_PRIVATE_KEY)
    tx_hash = w3.eth.send_raw_transaction(signed_tx.raw_transaction)
    receipt = w3.eth.wait_for_transaction_receipt(tx_hash)

    print(f"SUCCESS! Settled on blockchain. Tx Hash: {receipt.transactionHash.hex()}")


# ==========================================
# 4. RUN
# ==========================================
if __name__ == "__main__":
    rain_mm, dur_mins = collect_weather_data()
    print(f"\nFinal Sensor Reading: {rain_mm} mm over {dur_mins} mins")
    send_to_blockchain(rain_mm, dur_mins)
