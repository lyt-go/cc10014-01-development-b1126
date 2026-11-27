"""业务路由汇总：固定前缀的开工障碍路由先注册，通用资源路由随后兜底。"""
from __future__ import annotations

from app.routers import resource, start_work

ROUTERS = [start_work, resource]
