import os
from datetime import timedelta

class Config:
    """项目全局配置文件"""
    
    # ====================== 基础配置 ======================
    SECRET_KEY = os.environ.get('SECRET_KEY') or 'canteen-order-system-2026-super-secret-key'
    
    # ====================== 数据库配置 ======================
    SQLALCHEMY_DATABASE_URI = 'sqlite:///canteen.db'          # SQLite 本地数据库
    SQLALCHEMY_TRACK_MODIFICATIONS = False                    # 关闭信号追踪，提升性能
    SQLALCHEMY_ECHO = False                                   # 生产环境关闭SQL日志
    
    # ====================== 安全与会话配置 ======================
    SESSION_COOKIE_SECURE = False                             # 本地开发用False，生产环境改为True
    SESSION_COOKIE_HTTPONLY = True
    PERMANENT_SESSION_LIFETIME = timedelta(days=7)
    
    # ====================== Flask-SocketIO 配置 ======================
    SOCKETIO_MESSAGE_QUEUE = None                             # 本地开发使用内存队列
    
    # ====================== 打印机配置（达普 DP-628）======================
    # 接口类型：'ttl'（GPIO串口，推荐）/ 'usb'（USB即插即用）/ 'rs232'
    PRINTER_INTERFACE = 'ttl'
    # 串口设备路径（None = 自动探测）
    # TTL接法自动探测顺序：/dev/ttyAMA0 → /dev/ttyS0
    # USB接法自动探测顺序：/dev/ttyUSB0 → /dev/ttyUSB1
    PRINTER_PORT = None
    PRINTER_BAUDRATE = 9600                # DP-628 默认波特率
    
    # ====================== 开发/生产切换 ======================
    DEBUG = True                                   # 开发时保持True，上线改为False
    HOST = '0.0.0.0'
    PORT = 5000
    
    # ====================== 自定义配置 ======================
    SYSTEM_NAME = "校园食堂自助点餐系统"
    ORDER_PREFIX = "ORDER"                 # 订单号前缀（可选扩展）
    MAX_ORDER_ITEMS = 20                   # 单笔订单最大菜品数量


# 开发环境配置（可继承扩展）
class DevelopmentConfig(Config):
    DEBUG = True
    SQLALCHEMY_ECHO = True                 # 开发时打印SQL语句


# 生产环境配置（后续部署时使用）
class ProductionConfig(Config):
    DEBUG = False
    SQLALCHEMY_ECHO = False
    # 可在此处添加生产数据库（如PostgreSQL）


# 当前使用的配置（默认开发环境）
config = DevelopmentConfig