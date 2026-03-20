"""
运行时配置 API
支持前端切换后端模式 (local / api)
"""

from flask import request, jsonify

from . import config_bp
from ..config import Config, get_backend_mode, set_backend_mode


@config_bp.route('/mode', methods=['GET'])
def get_mode():
    """获取当前后端模式"""
    mode = get_backend_mode()
    return jsonify({
        "success": True,
        "data": {
            "mode": mode,
            "label": "Local Model" if mode == "local" else "API Model",
            "llm_model": Config.get_llm_config()["model"],
        }
    })


@config_bp.route('/mode', methods=['POST'])
def set_mode():
    """设置后端模式"""
    data = request.get_json() or {}
    mode = data.get('mode')

    if mode not in ('local', 'api'):
        return jsonify({
            "success": False,
            "error": "Invalid mode. Must be 'local' or 'api'."
        }), 400

    set_backend_mode(mode)
    llm_cfg = Config.get_llm_config()

    return jsonify({
        "success": True,
        "data": {
            "mode": mode,
            "label": "Local Model" if mode == "local" else "API Model",
            "llm_model": llm_cfg["model"],
        }
    })
