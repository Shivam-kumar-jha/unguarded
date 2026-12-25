"""Flask and SQLAlchemy: a before_request hook, decorators, class-based views and tenant filters."""

from functools import wraps

from flask import Flask, abort, g, redirect, request
from flask.views import MethodView
from sqlalchemy import StaticPool, create_engine, select
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column


class Base(DeclarativeBase):
    pass


class Order(Base):
    __tablename__ = "orders"
    id: Mapped[int] = mapped_column(primary_key=True)
    shop_id: Mapped[int]
    item: Mapped[str]


engine = create_engine("sqlite://", poolclass=StaticPool)
Base.metadata.create_all(engine)
with Session(engine) as db:
    db.add_all([Order(id=1, shop_id=1, item="tea"), Order(id=2, shop_id=2, item="soap")])
    db.commit()

USERS = {"tea": {"shop_id": 1, "role": "owner"}, "soap": {"shop_id": 2, "role": "clerk"}}
app = Flask(__name__)


@app.before_request
def load_user():
    g.user = USERS.get(request.headers.get("token"))


def login_required(view):
    @wraps(view)
    def wrapped(**kwargs):
        if g.user is None:
            return redirect("/login")
        return view(**kwargs)

    return wrapped


def owner_only(view):
    @wraps(view)
    def wrapped(**kwargs):
        if g.user["role"] != "owner":
            abort(403)
        return view(**kwargs)

    return wrapped


@app.get("/orders")
@login_required
def orders():
    with Session(engine) as db:
        found = db.scalars(select(Order).where(Order.shop_id == g.user["shop_id"]))
        return [order.item for order in found]


@app.get("/orders/<int:order_id>")
@login_required
def order(order_id):
    with Session(engine) as db:
        found = db.query(Order).filter_by(id=order_id, shop_id=g.user["shop_id"]).first()
        return {"item": found.item} if found else abort(404)


@app.get("/takings")
@login_required
@owner_only
def takings():
    return {"total": 10}


class Settings(MethodView):
    decorators = [owner_only, login_required]

    def get(self):
        return {"currency": "EUR"}


app.add_url_rule("/settings", view_func=Settings.as_view("settings"))
