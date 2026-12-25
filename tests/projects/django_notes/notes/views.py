"""Django: decorators, mixins, class decorators and filtered queries."""

from django.contrib.auth.decorators import login_required, user_passes_test
from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.http import JsonResponse
from django.shortcuts import get_object_or_404
from django.utils.decorators import method_decorator
from django.views import View

from .models import Note


@login_required
def notes(request):
    return JsonResponse({"notes": [note.text for note in Note.objects.filter(owner=request.user)]})


@login_required
def note(request, pk):
    return JsonResponse({"note": get_object_or_404(Note, pk=pk, owner=request.user).text})


@user_passes_test(lambda user: user.is_staff)
def numbers(request):
    return JsonResponse({"notes": Note.objects.count()})


class Profile(LoginRequiredMixin, View):
    def get(self, request):
        return JsonResponse({"name": request.user.get_username()})


class Staff(LoginRequiredMixin, UserPassesTestMixin, View):
    def test_func(self):
        return self.request.user.is_staff

    def get(self, request):
        return JsonResponse({"page": "staff"})


@method_decorator(login_required, name="dispatch")
class Help(View):
    def get(self, request):
        return JsonResponse({"page": "help"})


class About(View):
    def get(self, request):
        return JsonResponse({"page": "about"})
