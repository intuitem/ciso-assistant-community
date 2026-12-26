from django.db import models, transaction
from rest_framework import serializers

from core.models import AppliedControl, Policy
from core.serializer_fields import FieldsRelatedField
from core.serializers import (
    CollectionMembershipMixin,
    AssignmentNotificationMixin,
    BaseModelSerializer,
)
from iam.models import Folder, RoleAssignment

from .access import has_full_view
from .models import (
    DocumentContainer,
    DocumentRevision,
    DocumentTemplate,
    ManagedDocument,
)


class DocumentContainerReadSerializer(BaseModelSerializer):
    folder = FieldsRelatedField()
    # Views of the document's evidence: the policies and the other applied
    # controls it is attached to. The viewset masks them like related fields.
    policies = serializers.SerializerMethodField()
    applied_controls = serializers.SerializerMethodField()
    # Masked for a reader who cannot see evidence in the document's domain.
    evidence = FieldsRelatedField()
    task_templates = FieldsRelatedField(many=True)
    processings = FieldsRelatedField(many=True)
    assets = FieldsRelatedField(many=True)
    reviewers = FieldsRelatedField(many=True)
    filtering_labels = FieldsRelatedField(["id", "folder"], many=True)
    classification = serializers.SerializerMethodField()
    document_count = serializers.SerializerMethodField()
    status = serializers.SerializerMethodField()
    progress = serializers.SerializerMethodField()
    pending_revision = serializers.SerializerMethodField()
    source = serializers.SerializerMethodField()

    STATUS_PROGRESS = {
        DocumentRevision.Status.DRAFT: 25,
        DocumentRevision.Status.DEPRECATED: 0,
        DocumentRevision.Status.IN_REVIEW: 50,
        DocumentRevision.Status.CHANGE_REQUESTED: 50,
        DocumentRevision.Status.VALIDATED: 75,
        DocumentRevision.Status.PUBLISHED: 100,
    }

    class Meta:
        model = DocumentContainer
        fields = "__all__"

    def _attached(self, obj, *, policy: bool) -> list:
        # Through the evidence's own links rather than the model's views, so a
        # prefetch of `evidence__applied_controls` serves a whole list.
        evidence = getattr(obj, "evidence", None)
        if evidence is None:
            return []
        related = FieldsRelatedField()
        return [
            related.to_representation(control)
            for control in evidence.applied_controls.all()
            if (control.category == "policy") == policy
        ]

    def get_policies(self, obj):
        return self._attached(obj, policy=True)

    def get_applied_controls(self, obj):
        return self._attached(obj, policy=False)

    def _default_doc(self, obj):
        if not hasattr(obj, "_cached_default_doc"):
            docs = list(obj.documents.all())
            obj._cached_default_doc = next(
                (d for d in docs if d.default_locale), docs[0] if docs else None
            )
        return obj._cached_default_doc

    def get_source(self, obj):
        doc = self._default_doc(obj)
        if doc and doc.current_revision_id:
            rev = doc.current_revision
            if rev.status != DocumentRevision.Status.PUBLISHED and self._published_only(
                obj
            ):
                return None
            return rev.source
        return None

    def get_classification(self, obj):
        lvl = obj.classification
        if not lvl:
            return None
        # No "str" key on purpose: the table renders a related-object link when a
        # truthy `str` is present, but a colored chip (using `name`) when it isn't.
        return {
            "id": str(lvl.id),
            "name": lvl.label,
            "abbreviation": lvl.abbreviation,
            "hexcolor": lvl.hexcolor,
        }

    def _published_only(self, obj):
        request = self.context.get("request")
        return bool(request) and not has_full_view(request, DocumentContainer, obj.id)

    def get_document_count(self, obj):
        # Counts unpublished locales too, so it would reveal them.
        if self._published_only(obj):
            return None
        return len(obj.documents.all())

    def get_status(self, obj):
        """Workflow state of the container, taken from the default-locale
        document's current revision (falls back to any document)."""
        doc = self._default_doc(obj)
        if doc and doc.current_revision_id:
            status = doc.current_revision.status
            # Published-only readers may reach a container through another locale
            # while the default one is still a draft: never report draft state to them.
            if status != DocumentRevision.Status.PUBLISHED and self._published_only(
                obj
            ):
                return None
            return status
        return None

    def get_progress(self, obj):
        """Rough completion percentage derived from the workflow status."""
        doc = self._default_doc(obj)
        if doc and doc.current_revision_id:
            status = doc.current_revision.status
            if status != DocumentRevision.Status.PUBLISHED and self._published_only(
                obj
            ):
                return None
            return self.STATUS_PROGRESS.get(status)
        return None

    def get_pending_revision(self, obj):
        """Newest revision still in the approval loop, or None.

        `status` above reports the revision in force, which stays on the
        published one until a publish repoints it, so work in progress would
        otherwise never show up in the list. The revision in force is excluded:
        a new document points current_revision at its own draft, and reporting
        it here would show the same revision twice.
        """
        request = self.context.get("request")
        if request and not has_full_view(request, DocumentContainer, obj.id):
            return None
        doc = self._default_doc(obj)
        if not doc:
            return None
        rev = next(
            (
                r
                for r in sorted(
                    doc.revisions.all(), key=lambda r: r.version_number, reverse=True
                )
                if r.status in DocumentRevision.ACTIVE_STATUSES
                and r.id != doc.current_revision_id
            ),
            None,
        )
        if not rev:
            return None
        return {"version_number": rev.version_number, "status": rev.status}


class DocumentContainerWriteSerializer(
    CollectionMembershipMixin, AssignmentNotificationMixin, BaseModelSerializer
):
    assignment_notifications = {"reviewers": "object_review_assignment"}

    # Views of the document's evidence (DocumentContainer.applied_controls and
    # .policies): writing one attaches or detaches that evidence.
    ATTACHED_FIELDS = ("applied_controls", "policies")
    applied_controls = serializers.PrimaryKeyRelatedField(
        many=True, required=False, queryset=AppliedControl.objects.all()
    )
    policies = serializers.PrimaryKeyRelatedField(
        many=True, required=False, queryset=Policy.objects.all()
    )

    class Meta:
        model = DocumentContainer
        fields = "__all__"

    def _pop_attached(self, validated_data) -> dict:
        return {
            name: validated_data.pop(name)
            for name in self.ATTACHED_FIELDS
            if name in validated_data
        }

    @staticmethod
    def _apply_attached(container, attached: dict, shown: dict) -> None:
        """Each list is read as a change against what it showed before the edit:
        the document's evidence is attached to what was added and detached from
        what was removed. A list sent back unchanged changes nothing."""
        for name, controls in attached.items():
            before = shown.get(name, set())
            container.attach_to([c for c in controls if c.pk not in before])
            removed = before - {c.pk for c in controls}
            if removed:
                container.detach_from(AppliedControl.objects.filter(pk__in=removed))

    def create(self, validated_data):
        attached = self._pop_attached(validated_data)
        with transaction.atomic():
            container = super().create(validated_data)
            self._apply_attached(container, attached, {})
        return container

    def update(self, instance, validated_data):
        attached = self._pop_attached(validated_data)
        shown = {
            name: set(getattr(instance, name).values_list("pk", flat=True))
            for name in attached
        }
        with transaction.atomic():
            container = super().update(instance, validated_data)
            self._apply_attached(container, attached, shown)
        return container


class DocumentTemplateReadSerializer(BaseModelSerializer):
    folder = FieldsRelatedField()

    class Meta:
        model = DocumentTemplate
        fields = "__all__"


class DocumentTemplateWriteSerializer(BaseModelSerializer):
    class Meta:
        model = DocumentTemplate
        fields = "__all__"


class ManagedDocumentWriteSerializer(BaseModelSerializer):
    # Write-only inputs that resolve/seed the container; not model fields (the
    # legacy policy/document_type columns were dropped in the Stream A contract).
    policy = serializers.PrimaryKeyRelatedField(
        queryset=Policy.objects.all(),
        required=False,
        allow_null=True,
        write_only=True,
    )
    document_type = serializers.ChoiceField(
        choices=DocumentContainer.DocumentType.choices,
        required=False,
        write_only=True,
    )
    # First revision number, e.g. to carry over an existing document's history.
    initial_version = serializers.IntegerField(
        min_value=1, max_value=9999, default=1, required=False, write_only=True
    )

    class Meta:
        model = ManagedDocument
        fields = "__all__"
        # default_locale is derived in create() (one default per container) and
        # current_revision is maintained by publish()/upload/link actions — never
        # client-settable, else a PATCH could create two defaults or repoint the
        # served revision.
        read_only_fields = ["default_locale", "current_revision"]

    def create(self, validated_data):
        # Default locale to user's preferred language
        request = self.context.get("request")
        if "locale" not in validated_data or not validated_data.get("locale"):
            lang = "en"
            if (
                request
                and hasattr(request, "user")
                and hasattr(request.user, "get_preferences")
            ):
                lang = request.user.get_preferences().get("lang", "en")
            validated_data["locale"] = lang

        # Container inputs (write-only, not model fields).
        policy = validated_data.pop("policy", None)
        if policy is not None and validated_data.get("container") is not None:
            raise serializers.ValidationError(
                "Provide either policy or container, not both."
            )
        document_type = (
            validated_data.pop("document_type", None)
            or DocumentContainer.DocumentType.POLICY
        )
        if (
            policy is not None
            and document_type != DocumentContainer.DocumentType.POLICY
        ):
            # The text of a policy is told apart by its type among the documents
            # attached to the policy (DocumentContainer.text_of).
            raise serializers.ValidationError(
                {"document_type": "policyTextMustBeOfTypePolicy"}
            )
        initial_version = validated_data.pop("initial_version", 1)

        # Auto-create an initial draft revision atomically with the document
        author = request.user if request else None
        content = ""
        if template_name := validated_data.get("template_used"):
            locale = validated_data.get("locale", "en")
            accessible_ids = (
                RoleAssignment.get_viewable_object_ids(request.user, DocumentTemplate)
                if request
                else []
            )
            visible = DocumentTemplate.objects.filter(
                models.Q(id__in=accessible_ids) | models.Q(builtin=True)
            )
            template = (
                visible.filter(ref_id=template_name, locale=locale).first()
                or visible.filter(ref_id=template_name, locale="en").first()
            )
            if template:
                content = template.content
        with transaction.atomic():
            # Resolve the container that groups this document's locale variants.
            # Legacy/policy flow: one container per policy. Standalone: a fresh one.
            container = validated_data.get("container")
            if container is None:
                if policy is not None:
                    # Lock the policy row so concurrent creates for the same
                    # policy can't each build a duplicate container.
                    policy = Policy.objects.select_for_update().get(pk=policy.pk)
                    container = DocumentContainer.text_of(policy)
                    if container is None:
                        container = DocumentContainer.objects.create(
                            document_type=document_type,
                            name=validated_data.get("name")
                            or getattr(policy, "name", ""),
                            folder=policy.folder,
                        )
                        # The text of a policy is attached to it like any other
                        # document: through its evidence.
                        container.attach_to([policy])
                    else:
                        container = DocumentContainer.objects.select_for_update().get(
                            pk=container.pk
                        )
                else:
                    container = DocumentContainer.objects.create(
                        document_type=document_type,
                        name=validated_data.get("name", ""),
                        **(
                            {"folder": validated_data["folder"]}
                            if validated_data.get("folder")
                            else {}
                        ),
                    )
                validated_data["container"] = container
            else:
                container = DocumentContainer.objects.select_for_update().get(
                    pk=container.pk
                )
                validated_data["container"] = container

            # Set default_locale inside the transaction to avoid race conditions
            # where two concurrent creates both see no siblings and both set True
            has_siblings = (
                ManagedDocument.objects.select_for_update()
                .filter(container=container)
                .exists()
            )
            validated_data.setdefault("default_locale", not has_siblings)

            # Gate the add-permission check on the container's folder rather than
            # letting BaseModelSerializer fall back to the root folder.
            validated_data["folder"] = container.folder

            document = super().create(validated_data)
            revision = DocumentRevision.objects.create(
                document=document,
                version_number=initial_version,
                content=content,
                author=author,
            )
            document.current_revision = revision
            document.save()
        return document


class ManagedDocumentReadSerializer(BaseModelSerializer):
    folder = FieldsRelatedField()
    container = FieldsRelatedField()
    current_revision = FieldsRelatedField(
        fields=["id", "version_number", "status", "published_at", "author"],
    )
    revision_count = serializers.SerializerMethodField()
    latest_draft = serializers.SerializerMethodField()
    display_name = serializers.CharField(read_only=True)
    document_type = serializers.SerializerMethodField()

    class Meta:
        model = ManagedDocument
        fields = "__all__"

    def get_document_type(self, obj):
        return obj.container.document_type if obj.container_id else None

    def get_revision_count(self, obj):
        request = self.context.get("request")
        if request and not has_full_view(request, ManagedDocument, obj.id):
            return None
        return obj.revisions.count()

    def get_latest_draft(self, obj):
        request = self.context.get("request")
        if request and not has_full_view(request, ManagedDocument, obj.id):
            return None
        draft = obj.revisions.filter(status=DocumentRevision.Status.DRAFT).first()
        return str(draft.id) if draft else None


class DocumentRevisionWriteSerializer(BaseModelSerializer):
    class Meta:
        model = DocumentRevision
        fields = "__all__"
        # Workflow fields are managed exclusively by dedicated actions
        # (submit-for-review, approve, request-changes, start-editing, etc.)
        # and model methods — not directly writable via PATCH.
        read_only_fields = [
            "status",
            "reviewer",
            "reviewer_comments",
            "published_at",
            "pdf_snapshot",
            "editing_user",
            "editing_since",
            "version_number",
            "author",
        ]

    def create(self, validated_data):
        document = validated_data["document"]
        request = self.context.get("request")
        if request and not validated_data.get("author"):
            validated_data["author"] = request.user
        with transaction.atomic():
            # Lock existing revisions to prevent concurrent version_number collisions
            max_version = (
                DocumentRevision.objects.select_for_update()
                .filter(document=document)
                .aggregate(models.Max("version_number"))["version_number__max"]
            )
            validated_data["version_number"] = (max_version or 0) + 1
            return super().create(validated_data)


class DocumentRevisionReadSerializer(BaseModelSerializer):
    document = FieldsRelatedField()
    author = FieldsRelatedField(fields=["id", "email", "first_name", "last_name"])
    reviewer = FieldsRelatedField(fields=["id", "email", "first_name", "last_name"])
    status_display = serializers.CharField(source="get_status_display")

    class Meta:
        model = DocumentRevision
        fields = "__all__"

    def to_representation(self, instance):
        data = super().to_representation(instance)
        request = self.context.get("request")
        if request and not has_full_view(request, DocumentRevision, instance.id):
            for field in ("reviewer_comments", "editing_user", "editing_since"):
                data.pop(field, None)
        return data
