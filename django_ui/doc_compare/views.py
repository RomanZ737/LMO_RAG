from django.urls import reverse_lazy
from django.contrib.auth.mixins import LoginRequiredMixin
from django.views.generic import ListView, View, CreateView, UpdateView, DeleteView
from django.shortcuts import render
from django.core.cache import cache
from django.views.decorators.cache import cache_page
from django.utils.decorators import method_decorator


# @method_decorator(cache_page(60 * 15), name='dispatch')
class DocCompareView(LoginRequiredMixin, View):
    template_name = 'doc_compare/doc_compare.html'

    def get(self, request, *args, **kwargs):
        return render(request, self.template_name)


from django.shortcuts import render

# Create your views here.
