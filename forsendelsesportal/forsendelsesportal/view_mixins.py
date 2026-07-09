from django.views.generic import FormView

from forsendelsesportal.util import omit


class GetFormView(FormView):
    def get(self, request, *args, **kwargs):
        form = self.get_form()
        if form.is_valid():
            return self.form_valid(form)
        else:
            return self.form_invalid(form)  # pragma: no cover

    def form_valid(self, form, *args, **kwargs):
        return self.render_to_response(self.get_context_data(form=form))

    def get_form_kwargs(self):
        kwargs = {
            "initial": self.get_initial(),
            "prefix": self.get_prefix(),
        }
        if self.request.method in ("GET",) and omit(
            self.request.GET, "csrfmiddlewaretoken"
        ):  # pragma: no branch
            # If a GET request with data in the parameters,
            # populate the form with data from the parameters
            # If no parameters are set, the form will render initial data
            kwargs.update(
                {
                    "data": self.request.GET,
                    "files": self.request.FILES,
                }
            )
        return kwargs
