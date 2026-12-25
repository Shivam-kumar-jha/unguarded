from django.contrib.auth.decorators import login_required
from django.urls import path

from . import api, views

urlpatterns = [
    path("notes/", views.notes),
    path("notes/<int:pk>/", views.note),
    path("numbers/", views.numbers),
    path("profile/", views.Profile.as_view()),
    path("staff/", views.Staff.as_view()),
    path("help/", views.Help.as_view()),
    path("about/", login_required(views.About.as_view())),
    path("api/notes/<int:pk>/", api.Notes.as_view({"get": "retrieve"})),
    path("api/total/", api.Notes.as_view({"get": "total"}, permission_classes=[api.IsAdminUser])),
    path("api/ping/", api.Ping.as_view()),
    path("api/reports/", api.Reports.as_view()),
]
