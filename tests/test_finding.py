"""What counts as an access check, and what only looks like one."""

import ast
from textwrap import dedent

import pytest

from unguarded.inventory import checks_in
from unguarded.source import Settings, Source

FOUND = {
    # --- An `if` that turns the request away
    "fastapi owner": (
        """
        def read(item_id, current_user: CurrentUser):
            item = get(item_id)
            if item.owner_id != current_user.id:
                raise HTTPException(status_code=403, detail="Not yours")
            return item
        """,
        [("check", "if item.owner_id != current_user.id")],
    ),
    "flask abort": (
        """
        def edit(id):
            if post["author_id"] != g.user["id"]:
                abort(403)
        """,
        [("check", 'if post["author_id"] != g.user["id"]')],
    ),
    "a hidden 404": (
        """
        def read(request, pk):
            note = Note.objects.get(pk=pk)
            if note.owner != request.user:
                raise Http404
        """,
        [("check", "if note.owner != request.user")],
    ),
    "only the caller's half of the question": (
        """
        def read(id, me):
            item = get(id)
            if not item or item.owner_id != me.id:
                raise HTTPException(404)
        """,
        [("check", "if not item or item.owner_id != me.id")],
    ),
    "sent to log in": (
        """
        def page():
            if g.user is None:
                return redirect(url_for("auth.login"))
        """,
        [("check", "if g.user is None")],
    ),
    "refused in the else branch": (
        """
        def page(request):
            if request.user.is_staff:
                return render(request)
            else:
                return HttpResponseForbidden()
        """,
        [("check", "if request.user.is_staff")],
    ),
    "refused at the end": (
        """
        def page(user):
            if user.is_admin:
                return "ok"
            abort(403)
        """,
        [("check", "if user.is_admin")],
    ),
    "different ways to say no": (
        """
        def registered_only(view, request):
            if authed():
                return view()
            else:
                if request.is_json:
                    abort(403)
                else:
                    return redirect(url_for("auth.register"))
        """,
        [("check", "if authed()")],
    ),
    "a refusal inside a page": (
        """
        def setup(state, name):
            if is_admin():
                if state:
                    return render(name)
                else:
                    abort(404)
            else:
                abort(403)
        """,
        [("check", "if is_admin()")],
    ),
    "a condition inside a condition": (
        """
        def page(request, note):
            if not request.user.is_staff:
                if note.owner != request.user:
                    raise PermissionDenied
                note.views += 1
            return note
        """,
        [("check", "if note.owner != request.user")],
    ),
    "one no after another": (
        """
        def page(user):
            if user is None:
                raise HTTPException(401)
            if not user.is_admin:
                raise HTTPException(403)
        """,
        [("check", "if user is None"), ("check", "if not user.is_admin")],
    ),
    "a blocked account": (
        """
        def login(form):
            user = authenticate(form)
            if not user.is_active:
                raise HTTPException(status_code=400, detail="Inactive user")
        """,
        [("check", "if not user.is_active")],
    ),
    "status names": (
        """
        def page(user):
            if not allowed(user):
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN)
            if not allowed(user):
                return Response(status=HTTPStatus.FORBIDDEN)
            if not allowed(user):
                return {"error": "no"}, 403
            if not allowed(user):
                raise PermissionDenied
        """,
        [("check", "if not allowed(user)")] * 4,
    ),
    # --- Queries limited to the caller's data
    "sqlalchemy": (
        """
        def items(current_user: CurrentUser):
            return select(Item).where(Item.owner_id == current_user.id, Item.live == True)
        """,
        [("filter", ".where(Item.owner_id == current_user.id)")],
    ),
    "django orm": (
        """
        def note(request, pk):
            return get_object_or_404(Note, pk=pk, owner=request.user)
        """,
        [("filter", ".get_object_or_404(owner=request.user)")],
    ),
    "django view class": (
        """
        class Notes(ListView):
            def get_queryset(self):
                return Note.objects.filter(owner=self.request.user)
        """,
        [("filter", ".filter(owner=self.request.user)")],
    ),
    "a tenant": (
        """
        def invoices(tenant_id):
            return db.query(Invoice).filter(Invoice.tenant_id == tenant_id)
        """,
        [("filter", ".filter(Invoice.tenant_id == tenant_id)")],
    ),
    "public or mine, as one condition": (
        """
        def visible(request):
            return Note.objects.filter(Q(public=True) | Q(owner=request.user))
        """,
        [("filter", ".filter(Q(public=True) | Q(owner=request.user))")],
    ),
    "through a variable": (
        """
        def items():
            uid = session["user_id"]
            return Item.query.filter_by(owner_id=uid)
        """,
        [("filter", ".filter_by(owner_id=uid)")],
    ),
    # --- Decorators
    "decorators": (
        """
        @app.get("/")
        @login_required
        @permission_required("notes.view", raise_exception=True)
        def page(request): ...
        """,
        [("decorator", "@login_required"), ("decorator", '@permission_required("notes.view", raise_exception=True)')],
    ),
    "a decorator on a class": (
        """
        @method_decorator(login_required, name="dispatch")
        class Page(View): ...
        """,
        [("decorator", '@method_decorator(login_required, name="dispatch")')],
    ),
    "starlette": (
        """
        @requires(["authenticated", "admin"])
        async def page(request): ...
        """,
        [("decorator", '@requires(["authenticated", "admin"])')],
    ),
    "flask class views": (
        """
        class Page(MethodView):
            decorators = [login_required, cached]
        """,
        [("decorator", "login_required")],
    ),
    "django urls": (
        """
        urlpatterns = [
            path("a/", login_required(Page.as_view())),
            path("b/", login_required(permission_required("x")(page)), name="b"),
        ]
        """,
        [
            ("decorator", "login_required(Page.as_view())"),
            ("decorator", 'login_required(permission_required("x")(page))'),
            ("decorator", 'permission_required("x")(page)'),
        ],
    ),
    # --- Lists of requirements
    "fastapi dependencies": (
        """
        @router.get("/", dependencies=[Depends(get_current_superuser), Depends(rate_limit)])
        def users(): ...
        admin = APIRouter(dependencies=[Security(check, scopes=["admin"])])
        """,
        [("dependency", "Depends(get_current_superuser)"), ("dependency", 'Security(check, scopes=["admin"])')],
    ),
    "fastapi parameters that nothing uses": (
        """
        @router.get("/")
        def users(limit: int, admin: User = Depends(require_admin), db=Depends(get_db)):
            return db.users(limit)

        def stats(_: Annotated[User, Depends(get_current_user)], db: Session): ...

        @router.post("/")
        async def add(*, _: CurrentUser): ...

        def reset(user: AdminUser = Depends(), token=Security(verify, scopes=["admin"])): ...
        """,
        [
            ("dependency", "admin: User = Depends(require_admin)"),
            ("dependency", "_: Annotated[User, Depends(get_current_user)]"),
            ("dependency", "_: CurrentUser"),
            ("dependency", "user: AdminUser = Depends()"),
            ("dependency", 'token=Security(verify, scopes=["admin"])'),
        ],
    ),
    "django rest": (
        """
        class Notes(ModelViewSet):
            permission_classes = [IsAuthenticated, IsOwner | IsAdmin]

            @action(detail=True, permission_classes=(IsStaff,))
            def close(self, request, pk): ...

            def get_permissions(self):
                if self.action == "shared":
                    return [AllowAny()]
                return [IsAuthenticated()]
        """,
        [
            ("permission", "IsAuthenticated"),
            ("permission", "IsOwner | IsAdmin"),
            ("permission", "IsStaff"),
            ("permission", "IsAuthenticated()"),
        ],
    ),
    "django rest, whole project": (
        """
        REST_FRAMEWORK = {"DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"]}
        """,
        [("permission", '"rest_framework.permissions.IsAuthenticated"')],
    ),
    "django mixins": (
        """
        class Edit(LoginRequiredMixin, PermissionRequiredMixin, UpdateView): ...
        """,
        [("mixin", "LoginRequiredMixin"), ("mixin", "PermissionRequiredMixin")],
    ),
    # --- Methods that answer "is this allowed?"
    "a permission class": (
        """
        class IsOwner(BasePermission):
            def has_object_permission(self, request, view, obj):
                if request.user.is_banned:
                    return False
                return obj.owner == request.user
        """,
        [("check", "if request.user.is_banned"), ("rule", "return obj.owner == request.user")],
    ),
}

IGNORED = {
    "an ordinary not found": """
        def read(id, current_user):
            item = get(id)
            if not item:
                raise HTTPException(status_code=404)
        """,
    "a bad request": """
        def create(form, current_user):
            if form.size > current_user.quota:
                raise HTTPException(status_code=400)
        """,
    "a relation, not a right": """
        def unfollow(name):
            user = find(name)
            if not current_user.is_following(user):
                abort(404)
        """,
    "looking up the caller": """
        def me(request):
            a = User.objects.filter(id=request.user.id).first()
            b = Profile.objects.get(user=request.user)
            return a, get_object_or_404(Profile, user=request.user)
        """,
    "names that lift a check": """
        @login_not_required
        @csrf_exempt
        def page(request): ...
        """,
    "a callback": """
        @auth.verify_password
        def verify(name, password): ...
        """,
    "open to everyone": """
        class Page(APIView):
            permission_classes = [AllowAny]
        OPEN = {"DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.AllowAny"]}
        """,
    "an ordinary dependency": """
        @router.get("/", dependencies=[Depends(rate_limit)])
        def page(db=Depends(get_db), size: Annotated[int, Query()] = 10): ...
        """,
    "a caller that the route needs": """
        @router.get("/")
        def me(user: CurrentUser, admin: User = Depends(get_admin)):
            return user.name, admin.name
        """,
    "an ordinary function": """
        def log(message, user: CurrentUser): ...
        """,
    "someone else, inside the user class": """
        class User(Model):
            def is_following(self, user):
                return self.following.filter(followers.c.followed_id == user.id)
        """,
    "two ways to say no": """
        def refuse(request):
            if request.is_json:
                abort(403)
            return redirect(url_for("auth.login"))

        def refuse_again(user):
            if user is None:
                raise HTTPException(401)
            else:
                raise HTTPException(403)
        """,
    "a feature that is off for everybody": """
        def upload(request):
            if settings.UPLOADS_DISABLED:
                return HttpResponseForbidden()
            if bool(get_config("uploads", default=True)) is False:
                abort(403)
        """,
    "a setting of the whole application": """
        @require_team_mode
        def teams(): ...
        """,
    "a server error": """
        def page(user):
            if not user.is_admin:
                raise HTTPException(status_code=500)
        """,
    "marked by hand": """
        def page(user):
            if not user.is_admin:  # unguarded: ignore
                abort(403)
        """,
}


@pytest.mark.parametrize("name", FOUND)
def test_finds(name):
    code, expected = FOUND[name]
    assert [(c.kind, c.code) for c in checks_in(dedent(code), "app.py")] == expected


@pytest.mark.parametrize("name", IGNORED)
def test_leaves_alone(name):
    assert checks_in(dedent(IGNORED[name]), "app.py") == []


@pytest.mark.parametrize("name", FOUND)
def test_deleting_a_check_removes_that_one_and_no_other(name):
    text = dedent(FOUND[name][0])
    checks = checks_in(text, "app.py")
    for gone in checks:
        edited = Source(text).edited(gone.edits)
        ast.parse(edited)
        left = [(c.kind, c.code) for c in checks_in(edited, "app.py")]
        expected = [(c.kind, c.code) for c in checks if c is not gone]
        if name == "django urls":  # the outer wrapper's text contains the inner one
            assert len(left) == len(expected)
        else:
            assert left == expected


MISSED_TODAY = {
    "refused in an except block": """
        def current_user(token):
            try:
                return jwt.decode(token, KEY)
            except InvalidTokenError:
                raise HTTPException(status_code=403)
        """,
    "a condition built first": """
        def visible(request):
            mine = Q(public=True) | Q(owner=request.user)
            return Note.objects.filter(mine)
        """,
    "filtered in Python": """
        def mine(current_user):
            return [n for n in notes if n.owner_id == current_user.id]
        """,
    "raw SQL": """
        def mine():
            return db.execute("SELECT * FROM note WHERE owner_id = ?", (g.user["id"],))
        """,
}


@pytest.mark.parametrize("name", MISSED_TODAY)
def test_known_blind_spots(name):
    """These are real access checks that the finder does not see. The README says so."""
    assert checks_in(dedent(MISSED_TODAY[name]), "app.py") == []


def test_your_own_names():
    code = """
@paying_customers
def page(shopper):
    if order.buyer_id != shopper.id:
        abort(404)
"""
    assert checks_in(code, "app.py") == []
    settings = Settings(callers=frozenset({"shopper"}), guards=frozenset({"paying_customers"}))
    assert [c.kind for c in checks_in(code, "app.py", settings)] == ["decorator", "check"]


def test_positions_in_text_that_is_not_plain_ascii():
    text = 'def page(user):\n    name = "Zoë 🔑"; x = 1\n    if not user.is_admin: abort(403)\n    return "ключ"\n'
    [check] = checks_in(text, "app.py")
    assert check.line == 3
    assert Source(text).edited(check.edits) == 'def page(user):\n    name = "Zoë 🔑"; x = 1\n    return "ключ"\n'


def test_ids_stay_the_same_when_lines_move():
    code = "def page(user):\n    if not user.is_admin:\n        abort(403)\n"
    [before], [after] = checks_in(code, "app.py"), checks_in("import os\n\n\n" + code, "app.py")
    assert before.id == after.id == "app.py::page::check"
    assert before.line != after.line
