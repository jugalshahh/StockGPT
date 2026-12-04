from dataclasses import dataclass
from typing import Literal

@dataclass
class TradeCharges:
    turnover: float
    brokerage: float
    stt: float
    exchange_charges: float
    sebi_charges: float
    stamp_duty: float
    gst: float
    total_charges: float
    net_amount: float
    dp_charges: float = 0.0  # Amount deducted on buy (turnover + charges) or credited on sell (turnover - charges)

DP_CHARGE = round(13.0 * 1.18, 2)        # ₹15.34 per scrip per sell day (CDSL ₹3.5 + broker ₹9.5, plus GST)
AUTO_SQUAREOFF_FEE = round(50.0 * 1.18, 2)  # ₹59 per order for broker-initiated MIS square-off


def calculate_indian_charges(
    action: Literal["BUY", "SELL"],
    quantity: int,
    price: float,
    product_type: Literal["CNC", "MIS"] = "CNC",
    flat_brokerage: float = 20.0,
    include_dp: bool = False,
) -> TradeCharges:
    """
    Calculates exact Indian equity trading charges modeled after Zerodha's equity charges calculator:
    - Equity Delivery (CNC):
        - Brokerage: Zero Brokerage (₹0)
        - STT (Securities Transaction Tax): 0.1% on both Buy and Sell
        - Exchange Transaction Charges: 0.00307% (NSE)
        - SEBI Turnover Charges: ₹10 per crore (0.0001%)
        - Stamp Duty: 0.015% (₹1500 per crore) on Buy only
        - GST: 18% on (Brokerage + Exchange Transaction Charges + SEBI Charges)
    - Equity Intraday (MIS):
        - Brokerage: 0.03% or ₹20/executed order, whichever is lower
        - STT: 0.025% on Sell side only (0% on Buy)
        - Exchange Transaction Charges: 0.00307% (NSE)
        - SEBI Turnover Charges: ₹10 per crore (0.0001%)
        - Stamp Duty: 0.003% (₹300 per crore) on Buy only
        - GST: 18% on (Brokerage + Exchange Transaction Charges + SEBI Charges)
    """
    turnover = round(quantity * price, 2)
    
    if product_type == "CNC":
        # Zerodha Equity Delivery Brokerage is flat ₹0
        brokerage = 0.0
        # STT is 0.1% on both Buy and Sell
        stt = round(turnover * 0.001, 2)
        # Stamp duty is 0.015% on Buy only
        stamp_duty = round(turnover * 0.00015, 2) if action == "BUY" else 0.0
    else:  # MIS (Intraday)
        # Zerodha Intraday Brokerage is 0.03% or ₹20 whichever is lower
        brokerage = round(min(flat_brokerage, turnover * 0.0003), 2)
        # STT is 0.025% on Sell only
        stt = round(turnover * 0.00025, 2) if action == "SELL" else 0.0
        # Stamp duty is 0.003% on Buy only
        stamp_duty = round(turnover * 0.00003, 2) if action == "BUY" else 0.0
        
    # NSE transaction charges: 0.00307% (Zerodha charges page, Dec 2026)
    exchange_charges = round(turnover * 0.0000307, 2)
    # SEBI turnover charges: ₹10 per crore (0.0001%)
    sebi_charges = round(turnover * 0.000001, 2)
    
    # 18% GST applies to Brokerage + Exchange Transaction Charges + SEBI charges
    gst = round((brokerage + exchange_charges + sebi_charges) * 0.18, 2)
    
    # Depository (DP) charge: ₹13 + 18% GST per scrip when delivery shares leave the demat account (CNC sell)
    dp_charges = DP_CHARGE if (include_dp and action == "SELL" and product_type == "CNC") else 0.0
    total_charges = round(brokerage + stt + exchange_charges + sebi_charges + stamp_duty + gst + dp_charges, 2)
    
    if action == "BUY":
        net_amount = round(turnover + total_charges, 2)
    else:
        net_amount = round(turnover - total_charges, 2)
        
    return TradeCharges(
        turnover=turnover,
        brokerage=brokerage,
        stt=stt,
        exchange_charges=exchange_charges,
        sebi_charges=sebi_charges,
        stamp_duty=stamp_duty,
        gst=gst,
        total_charges=total_charges,
        net_amount=net_amount,
        dp_charges=dp_charges,
    )
