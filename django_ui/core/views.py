from django.urls import reverse_lazy
from django.contrib.auth.mixins import LoginRequiredMixin
from django.views.generic import ListView, View, CreateView, UpdateView, DeleteView
from django.shortcuts import render


class SearchView(LoginRequiredMixin, View):
    template_name = 'core/search.html'
    def get(self, request, *args, **kwargs):
        return render(request, self.template_name)