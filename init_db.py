from app import create_app
from database.models import db, Category, Dish

# 正确接收返回值
app, socketio = create_app()

with app.app_context():
    db.create_all()

    if Category.query.count() == 0:
        categories = [
            Category(name='主食', sort_order=1),
            Category(name='热菜', sort_order=2),
            Category(name='凉菜', sort_order=3),
            Category(name='汤羹', sort_order=4),
            Category(name='饮品', sort_order=5),
        ]
        db.session.add_all(categories)
        db.session.commit()

    if Dish.query.count() == 0:
        dishes = [
            Dish(name='宫保鸡丁', price=28.0, category_id=2, description='经典川菜，微辣'),
            Dish(name='鱼香肉丝', price=25.0, category_id=2, description='酸甜可口'),
            Dish(name='米饭', price=2.0, category_id=1, description='东北大米'),
            Dish(name='酸辣汤', price=18.0, category_id=4, description='开胃汤品'),
            Dish(name='可乐', price=5.0, category_id=5, description='冰镇可乐'),
        ]
        db.session.add_all(dishes)
        db.session.commit()

    print("✅ 数据库初始化完成！共创建 5 个分类、5 个示例菜品")