"""
訂單路由 —— 從 monolith app.py 拆出，使用 Blueprint 管理。
"""

from flask import Blueprint, jsonify, request
from flask_login import current_user, login_required

from src.orders import services

orders_bp = Blueprint("orders", __name__, url_prefix="/api/orders")


@orders_bp.route("", methods=["POST"])
@login_required
def create_new_order():
    """建立新訂單。"""
    data = request.get_json()
    order, error = services.create_order(
        user_id=current_user.id,
        items=data.get("items", []),
        shipping_address=data.get("shipping_address", ""),
    )
    if error:
        return jsonify({"error": error}), 400
    return jsonify({"message": "訂單已建立", "order_id": order.id}), 201


@orders_bp.route("/<int:order_id>", methods=["GET"])
@login_required
def get_order(order_id):
    """取得訂單詳情。"""
    detail, error = services.get_order_detail(current_user.id, order_id)
    if error:
        return jsonify({"error": error}), 404
    return jsonify(detail)


@orders_bp.route("/<int:order_id>/cancel", methods=["POST"])
@login_required
def cancel(order_id):
    """取消訂單。"""
    success, message = services.cancel_order(current_user.id, order_id)
    status = 200 if success else 400
    return jsonify({"message": message}), status


@orders_bp.route("/<int:order_id>/process", methods=["POST"])
@login_required
def process(order_id):
    """管理員處理訂單（需要管理員權限）。"""
    if not current_user.is_admin:
        return jsonify({"error": "需要管理員權限"}), 403
    success, message = services.process_order(order_id)
    status = 200 if success else 400
    return jsonify({"message": message}), status


@orders_bp.route("/<int:order_id>/ship", methods=["POST"])
@login_required
def ship(order_id):
    """出貨（需要管理員權限）。"""
    if not current_user.is_admin:
        return jsonify({"error": "需要管理員權限"}), 403
    data = request.get_json() or {}
    success, message = services.ship_order(order_id, data.get("tracking_number"))
    status = 200 if success else 400
    return jsonify({"message": message}), status
