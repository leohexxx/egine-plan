"""
统一日志工具 V6

功能:
  - 提供全项目统一的 logging 配置
  - 支持控制台输出 + 文件输出
  - 可通过环境变量 LOG_LEVEL 控制日志级别
  - 向后兼容：print 风格的格式化输出

用法:
  from engine_plan.log_utils import get_logger
  logger = get_logger(__name__)
  logger.info("消息")
  logger.debug("调试信息")
"""
import logging
import os
import sys
from pathlib import Path

_INITIALIZED = False


def _init_logging():
    """初始化全局日志配置（只执行一次）"""
    global _INITIALIZED
    if _INITIALIZED:
        return

    level_name = os.environ.get("LOG_LEVEL", "INFO").upper()
    level = getattr(logging, level_name, logging.INFO)

    # 日志格式
    formatter = logging.Formatter(
        fmt="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )

    # 控制台 handler
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setLevel(level)
    console_handler.setFormatter(formatter)

    # 文件 handler（可选，通过 LOG_FILE 环境变量启用）
    log_file = os.environ.get("LOG_FILE", "")
    file_handler = None
    if log_file:
        log_path = Path(log_file)
        log_path.parent.mkdir(parents=True, exist_ok=True)
        file_handler = logging.FileHandler(str(log_path), encoding="utf-8")
        file_handler.setLevel(logging.DEBUG)  # 文件始终记录 DEBUG 级别
        file_handler.setFormatter(formatter)

    # 配置 root logger
    root_logger = logging.getLogger()
    root_logger.setLevel(logging.DEBUG)
    root_logger.addHandler(console_handler)
    if file_handler:
        root_logger.addHandler(file_handler)

    _INITIALIZED = True


def get_logger(name: str) -> logging.Logger:
    """
    获取命名 logger。

    自动初始化全局配置（首次调用时）。
    """
    _init_logging()
    return logging.getLogger(name)


def set_log_level(level: str | int):
    """
    运行时调整日志级别。

    Args:
        level: "DEBUG" / "INFO" / "WARNING" / "ERROR" 或 logging 常量
    """
    if isinstance(level, str):
        level = getattr(logging, level.upper(), logging.INFO)
    root_logger = logging.getLogger()
    root_logger.setLevel(level)
    for handler in root_logger.handlers:
        if isinstance(handler, logging.StreamHandler) and not isinstance(handler, logging.FileHandler):
            handler.setLevel(level)
