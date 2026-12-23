from flask import Flask, render_template, jsonify, request, send_from_directory
from flask_socketio import SocketIO, emit
from flask_cors import CORS
from database.models import db
from datetime import datetime
from hardware.printer import ThermalPrinter
from werkzeug.utils import secure_filename
import os
import random

# ==================== 图片上传配置 ====================
UPLOAD_FOLDER = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'static', 'images')
ALLOWED_EXTENSIONS = {'png', 'jpg', 'jpeg', 'gif', 'webp'}
MAX_CONTENT_LENGTH = 2 * 1024 * 1024  # 单张最大2MB

def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS

# 如果有config.py，可以导入（可选）
# from config import config

def create_app():
    app = Flask(__name__)
    app.config['SECRET_KEY'] = 'your-secret-key-here'
    app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///canteen.db'
    app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
    # 图片上传配置
    app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER
    app.config['MAX_CONTENT_LENGTH'] = MAX_CONTENT_LENGTH
    
    # 确保上传目录存在
    os.makedirs(UPLOAD_FOLDER, exist_ok=True)
    
    # 如果使用config.py，替换为：
    # app.config.from_object(config)
    
    CORS(app)
    socketio = SocketIO(app, cors_allowed_origins="*")
    
    db.init_app(app)
    
    return app, socketio

app, socketio = create_app()

# ============ 页面路由 ============
@app.route('/')
def index():
    """主点餐页面"""
    return render_template('index.html')

@app.route('/kitchen')
def kitchen():
    """后厨显示页面"""
    return render_template('kitchen.html')

@app.route('/admin')
def admin():
    """管理后台"""
    return render_template('admin.html')

# ============ API 路由 ============
@app.route('/api/dishes')
def get_dishes():
    """获取所有菜品"""
    from database.models import Dish, Category
    dishes = Dish.query.filter_by(is_available=True).all()
    result = []
    for dish in dishes:
        result.append({
            'id': dish.id,
            'name': dish.name,
            'price': dish.price,
            'description': dish.description,
            'image_url': dish.image_url or '',
            'category': dish.category.name if dish.category else '未分类'
        })
    return jsonify(result)

@app.route('/api/categories')
def get_categories():
    """获取所有分类"""
    from database.models import Category
    categories = Category.query.filter_by(is_active=True).order_by(Category.sort_order).all()
    result = [{'id': c.id, 'name': c.name} for c in categories]
    return jsonify(result)

@app.route('/api/orders/pending')
def get_pending_orders():
    """获取非已完成订单（供后厨加载）"""
    from database.models import Order
    # 后厨需要看到所有未完成状态的订单
    active_orders = Order.query.filter(
        Order.status.in_(['pending', 'cooking', 'ready'])
    ).order_by(Order.created_at.desc()).all()
    result = []
    for o in active_orders:
        result.append({
            'id': o.id,                   # kitchen.html 使用 order.id，此处统一用 id
            'order_number': o.order_number,
            'table_number': o.table_number,
            'status': o.status,
            'created_at': o.created_at.strftime('%Y-%m-%d %H:%M:%S'),
            'items': [
                {
                    'dish_name': i.dish.name,
                    'quantity': i.quantity,
                    'notes': i.notes
                } for i in o.items
            ]
        })
    return jsonify(result)

@app.route('/api/orders', methods=['POST'])
def create_order():
    """创建新订单"""
    from database.models import Order, OrderItem, Dish, db
    data = request.json
    
    # 生成订单号
    today = datetime.now().strftime('%Y%m%d')
    last_order = Order.query.filter(Order.order_number.like(f'{today}-%')).order_by(Order.id.desc()).first()
    if last_order:
        last_num = int(last_order.order_number.split('-')[1])
        new_num = f'{today}-{last_num + 1:03d}'
    else:
        new_num = f'{today}-001'
    
    # 创建订单
    order = Order(
        order_number=new_num,
        table_number=data.get('table_number', 'A01'),
        status='pending'
    )
    
    total_amount = 0
    items = []
    
    # 添加订单项
    for item in data['items']:
        dish = Dish.query.get(item['dish_id'])
        if dish:
            order_item = OrderItem(
                dish_id=dish.id,
                quantity=item['quantity'],
                price=dish.price,
                notes=item.get('notes', '')
            )
            items.append(order_item)
            total_amount += dish.price * item['quantity']
    
    order.total_amount = total_amount
    db.session.add(order)
    
    for item in items:
        item.order_id = order.id
        db.session.add(item)
    
    db.session.commit()
    
    # 通过SocketIO通知后厨
    socketio.emit('new_order', {
        'order_id': order.id,
        'order_number': order.order_number,
        'table_number': order.table_number,
        'items': [
            {
                'dish_name': item.dish.name,
                'quantity': item.quantity,
                'notes': item.notes
            } for item in items
        ]
    })
    
    # 自动打印小票（使用 config 中的接口配置）
    try:
        printer = ThermalPrinter(
            port=app.config.get('PRINTER_PORT', None),
            baudrate=app.config.get('PRINTER_BAUDRATE', 9600),
            interface=app.config.get('PRINTER_INTERFACE', 'ttl')
        )
        printer.print_order({
            'order_number': order.order_number,
            'table_number': order.table_number,
            'time': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
            'items': [{'dish_name': item.dish.name, 'quantity': item.quantity, 'price': item.dish.price} for item in items],
            'total_amount': order.total_amount
        })
        printer.close()
    except Exception as e:
        app.logger.warning(f"打印小票失败（不影响下单）: {e}")
    
    return jsonify({
        'success': True,
        'order_id': order.id,
        'order_number': order.order_number
    })

# ============ 管理API ============
@app.route('/api/admin/dashboard')
def admin_dashboard():
    """获取仪表盘数据"""
    from database.models import Order, Dish, db
    from datetime import datetime, timedelta
    
    today = datetime.now().date()
    
    # 今日订单数
    today_orders = Order.query.filter(
        db.func.date(Order.created_at) == today
    ).count()
    
    # 今日销售额
    today_sales_result = db.session.query(
        db.func.sum(Order.total_amount)
    ).filter(
        db.func.date(Order.created_at) == today
    ).first()
    today_sales = today_sales_result[0] or 0
    
    # 活跃菜品数
    active_dishes = Dish.query.filter_by(is_available=True).count()
    
    # 近期订单
    recent_orders = Order.query.order_by(Order.created_at.desc()).limit(10).all()
    recent_orders_data = []
    for order in recent_orders:
        recent_orders_data.append({
            'order_number': order.order_number,
            'table_number': order.table_number,
            'total_amount': order.total_amount,
            'status': order.status,
            'created_at': order.created_at.isoformat()
        })
    
    return jsonify({
        'today_orders': today_orders,
        'today_sales': float(today_sales),
        'online_devices': 1,  # 简化处理
        'active_dishes': active_dishes,
        'recent_orders': recent_orders_data
    })

@app.route('/api/admin/categories', methods=['GET', 'POST'])
def admin_categories():
    """分类管理"""
    from database.models import Category, db
    
    if request.method == 'GET':
        categories = Category.query.all()
        result = []
        for cat in categories:
            result.append({
                'id': cat.id,
                'name': cat.name,
                'sort_order': cat.sort_order,
                'dish_count': len(cat.dishes),  # 计算菜品数量
                'is_active': cat.is_active
            })
        return jsonify(result)
    
    elif request.method == 'POST':
        data = request.json
        category = Category(
            name=data['name'],
            sort_order=data.get('sort_order', 0)
        )
        db.session.add(category)
        db.session.commit()
        return jsonify({'success': True, 'id': category.id})
@app.route('/api/admin/categories/<int:cat_id>', methods=['PATCH', 'DELETE'])
def admin_category_detail(cat_id):
    """分类编辑 / 启用禁用 / 删除"""
    from database.models import Category, db
    cat = Category.query.get_or_404(cat_id)

    if request.method == 'DELETE':
        db.session.delete(cat)
        db.session.commit()
        return jsonify({'success': True})

    data = request.json or {}
    if 'name' in data:
        cat.name = data['name']
    if 'is_active' in data:
        cat.is_active = bool(data['is_active'])
    if 'sort_order' in data:
        cat.sort_order = int(data['sort_order'])
    db.session.commit()
    return jsonify({'success': True})


@app.route('/api/admin/dishes', methods=['GET', 'POST'])
def admin_dishes():
    """菜品管理"""
    from database.models import Dish, Category, db
    
    if request.method == 'GET':
        dishes = Dish.query.all()
        result = []
        for dish in dishes:
            result.append({
                'id': dish.id,
                'name': dish.name,
                'price': dish.price,
                'category_id': dish.category_id,
                'category_name': dish.category.name if dish.category else '',
                'description': dish.description,
                'image_url': dish.image_url or '',
                'is_available': dish.is_available,
                'sales_count': dish.sales_count,
                'created_at': dish.created_at.isoformat()
            })
        return jsonify(result)
    
    elif request.method == 'POST':
        data = request.json
        dish = Dish(
            name=data['name'],
            price=data['price'],
            category_id=data.get('category_id'),
            description=data.get('description', ''),
            image_url=data.get('image_url', '')
        )
        db.session.add(dish)
        db.session.commit()
        return jsonify({'success': True, 'id': dish.id})

@app.route('/api/admin/dishes/<int:dish_id>', methods=['PUT', 'PATCH', 'DELETE'])
def admin_dish_detail(dish_id):
    """菜品编辑 / 上下架 / 删除"""
    from database.models import Dish, db
    dish = Dish.query.get_or_404(dish_id)

    if request.method == 'DELETE':
        db.session.delete(dish)
        db.session.commit()
        return jsonify({'success': True})

    data = request.json or {}

    # PATCH 专用：仅切换 is_available
    if request.method == 'PATCH':
        if 'is_available' in data:
            dish.is_available = bool(data['is_available'])
        db.session.commit()
        return jsonify({'success': True, 'is_available': dish.is_available})

    # PUT：全量更新
    dish.name = data.get('name', dish.name)
    dish.price = float(data.get('price', dish.price))
    dish.description = data.get('description', dish.description)
    dish.category_id = data.get('category_id', dish.category_id)
    if 'image_url' in data:
        dish.image_url = data['image_url']
    dish.is_available = data.get('is_available', dish.is_available)
    db.session.commit()
    return jsonify({'success': True})


@app.route('/api/admin/orders', methods=['GET'])
def admin_orders():
    """订单列表查询，支持 start_date / end_date 过滤"""
    from database.models import Order
    from datetime import datetime, timedelta

    start_date_str = request.args.get('start_date')
    end_date_str = request.args.get('end_date')

    query = Order.query
    if start_date_str:
        try:
            start_dt = datetime.strptime(start_date_str, '%Y-%m-%d')
            query = query.filter(Order.created_at >= start_dt)
        except ValueError:
            pass
    if end_date_str:
        try:
            end_dt = datetime.strptime(end_date_str, '%Y-%m-%d') + timedelta(days=1)
            query = query.filter(Order.created_at < end_dt)
        except ValueError:
            pass

    orders = query.order_by(Order.created_at.desc()).all()
    result = []
    for o in orders:
        result.append({
            'id': o.id,
            'order_number': o.order_number,
            'table_number': o.table_number,
            'total_amount': o.total_amount,
            'status': o.status,
            'created_at': o.created_at.isoformat(),
            'items': [
                {
                    'dish_name': i.dish.name,
                    'quantity': i.quantity,
                    'price': i.price,
                    'notes': i.notes
                } for i in o.items
            ]
        })
    return jsonify(result)


@app.route('/api/admin/printer-settings', methods=['POST'])
def save_printer_settings():
    """保存打印机设置（写入运行时配置，重启后失效；如需持久化可写入config.py或数据库）"""
    data = request.json or {}
    port      = data.get('port', None)
    baudrate  = int(data.get('baudrate', 9600))
    interface = data.get('interface', 'ttl')   # 新增：接口类型 ttl/usb/rs232

    app.config['PRINTER_PORT']      = port
    app.config['PRINTER_BAUDRATE']  = baudrate
    app.config['PRINTER_INTERFACE'] = interface

    return jsonify({'success': True, 'port': port, 'baudrate': baudrate, 'interface': interface})


@app.route('/api/statistics/top-sales')
def top_sales():
    """销量排行榜"""
    from database.models import Dish, db
    from datetime import datetime, timedelta
    
    # 过去7天
    seven_days_ago = datetime.now() - timedelta(days=7)
    
    # 简化处理：直接按总销量排序
    top_dishes = Dish.query.filter(Dish.sales_count > 0)\
        .order_by(Dish.sales_count.desc())\
        .limit(10).all()
    
    result = []
    for dish in top_dishes:
        result.append({
            'dish_name': dish.name,
            'sales_count': dish.sales_count,
            'price': dish.price,
            'total_sales': dish.sales_count * dish.price
        })
    
    return jsonify(result)

@app.route('/api/statistics/daily-trend')
def daily_trend():
    """日销售额趋势"""
    from database.models import Order, db
    from datetime import datetime, timedelta
    
    days = int(request.args.get('days', 7))
    end_date = datetime.now().date()
    start_date = end_date - timedelta(days=days-1)
    
    # 生成日期序列
    date_list = []
    current_date = start_date
    while current_date <= end_date:
        date_list.append(current_date.strftime('%m-%d'))
        current_date += timedelta(days=1)
    
    # 查询每日销售额
    daily_sales = []
    for i in range(days):
        target_date = end_date - timedelta(days=i)
        result = db.session.query(
            db.func.sum(Order.total_amount)
        ).filter(
            db.func.date(Order.created_at) == target_date
        ).first()
        
        total = result[0] or 0
        daily_sales.append({
            'date': target_date.strftime('%m-%d'),
            'total_sales': float(total)
        })
    
    # 按日期正序
    daily_sales.reverse()
    
    return jsonify(daily_sales)

# ============ 打印机相关API ============
@app.route('/api/admin/test-printer', methods=['POST'])
def test_printer():
    """测试打印机"""
    from hardware.printer import ThermalPrinter
    
    try:
        printer = ThermalPrinter(
            port=app.config.get('PRINTER_PORT', None),
            baudrate=app.config.get('PRINTER_BAUDRATE', 9600),
            interface=app.config.get('PRINTER_INTERFACE', 'ttl')
        )
        printer.test_print()
        printer.close()
        return jsonify({'success': True, 'message': '测试打印指令已发送'})
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)}), 500


# ==================== 图片上传API ====================
@app.route('/api/upload/image', methods=['POST'])
def upload_image():
    """
    上传菜品图片
    接受 multipart/form-data，字段名 'file'
    返回：{ success: true, image_url: '/static/images/xxx.jpg' }
    """
    if 'file' not in request.files:
        return jsonify({'success': False, 'message': '未选择文件'}), 400
    
    file = request.files['file']
    
    if file.filename == '':
        return jsonify({'success': False, 'message': '未选择文件'}), 400
    
    if file and allowed_file(file.filename):
        # 安全文件名 + 时间戳防重名
        filename = secure_filename(file.filename)
        name, ext = os.path.splitext(filename)
        timestamp = datetime.now().strftime('%Y%m%d%H%M%S')
        unique_filename = f"{name}_{timestamp}{ext}"
        
        save_path = os.path.join(app.config['UPLOAD_FOLDER'], unique_filename)
        file.save(save_path)
        
        # 返回可访问的 URL 路径
        image_url = f'/static/images/{unique_filename}'
        
        return jsonify({
            'success': True,
            'image_url': image_url,
            'filename': unique_filename
        })
    
    return jsonify({'success': False, 'message': '不支持的文件格式，请上传 png/jpg/jpeg/gif/webp 图片'}), 400


@app.route('/api/upload/delete', methods=['POST'])
def delete_uploaded_image():
    """删除已上传的图片"""
    data = request.json or {}
    image_url = data.get('image_url', '')
    
    if not image_url:
        return jsonify({'success': False, 'message': '缺少 image_url'}), 400
    
    # 从 URL 提取文件名（如 /static/images/xxx.jpg → xxx.jpg）
    filename = os.path.basename(image_url)
    filepath = os.path.join(app.config['UPLOAD_FOLDER'], filename)
    
    if os.path.exists(filepath):
        try:
            os.remove(filepath)
            return jsonify({'success': True})
        except Exception as e:
            return jsonify({'success': False, 'message': f'删除失败: {e}'}), 500
    else:
        # 文件不存在也返回成功（幂等）
        return jsonify({'success': True})

# ============ SocketIO 事件 ============
@socketio.on('connect')
def handle_connect():
    print('客户端已连接')

@socketio.on('disconnect')
def handle_disconnect():
    print('客户端已断开')

@socketio.on('update_order_status')
def handle_update_order_status(data):
    """更新订单状态"""
    from database.models import Order, db
    from datetime import datetime
    
    order = Order.query.get(data['order_id'])
    if order:
        order.status = data['status']
        if data['status'] == 'completed':
            order.completed_at = datetime.now()
        db.session.commit()
        
        # 广播状态更新
        emit('order_status_updated', {
            'order_id': order.id,
            'status': order.status
        }, broadcast=True)

if __name__ == '__main__':
    socketio.run(app, host='0.0.0.0', port=5000, debug=True)