from django.db.models import Exists, OuterRef, Q, QuerySet
from rest_framework.filters import SearchFilter


class LabelSearchFilter(SearchFilter):
    """DRF search that also matches the filtering labels of models that have them.

    Each search word must match one search field or one label the requester can
    read. Each word gets its own label subquery, so "rouge bleu" finds an object
    labelled both, and a hidden label never decides what a search returns.
    """

    def filter_queryset(self, request, queryset, view):
        from core.models import FilteringLabel
        from iam.models import RoleAssignment

        search_fields = self.get_search_fields(view, request)
        search_terms = self.get_search_terms(request)
        # Libraries label with LibraryFilteringLabel: they keep the plain search.
        if not (
            search_fields
            and search_terms
            and isinstance(queryset, QuerySet)
            and any(
                f.name == "filtering_labels" and f.related_model is FilteringLabel
                for f in queryset.model._meta.get_fields()
            )
        ):
            return super().filter_queryset(request, queryset, view)

        visible_labels = FilteringLabel.objects.filter(
            id__in=RoleAssignment.get_viewable_object_ids(request.user, FilteringLabel)
        )
        orm_lookups = [
            self.construct_search(str(field), queryset) for field in search_fields
        ]
        base = queryset
        for term in search_terms:
            labelled = queryset.model.objects.filter(
                filtering_labels__in=visible_labels.filter(label__icontains=term)
            ).values("pk")
            condition = Q(pk__in=labelled)
            for lookup in orm_lookups:
                condition |= Q(**{lookup: term})
            queryset = queryset.filter(condition)

        # Same de-duplication as DRF's SearchFilter.
        if self.must_call_distinct(queryset, search_fields):
            queryset = base.filter(Exists(queryset.filter(pk=OuterRef("pk"))))
        return queryset
