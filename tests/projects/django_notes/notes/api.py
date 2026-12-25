"""Django REST: project-wide, per-class, per-action and per-object permissions."""

from rest_framework.decorators import action
from rest_framework.permissions import AllowAny, BasePermission, IsAdminUser, IsAuthenticated
from rest_framework.response import Response
from rest_framework.serializers import ModelSerializer
from rest_framework.views import APIView
from rest_framework.viewsets import ModelViewSet

from .models import Note


class IsOwner(BasePermission):
    def has_object_permission(self, request, view, obj):
        return obj.owner == request.user


class NoteSerializer(ModelSerializer):
    class Meta:
        model = Note
        fields = ["text"]


class Notes(ModelViewSet):
    queryset = Note.objects.all()
    serializer_class = NoteSerializer
    permission_classes = [IsAuthenticated, IsOwner]

    @action(detail=False, permission_classes=[IsAdminUser])
    def total(self, request):
        return Response({"total": self.queryset.count()})


class Ping(APIView):
    def get(self, request):
        return Response({"ping": "pong"})


class Reports(APIView):
    def get_permissions(self):
        if self.request.method == "GET":
            return [AllowAny()]
        return [IsAdminUser()]

    def get(self, request):
        return Response({"reports": 0})

    def post(self, request):
        return Response({"reports": 1})
