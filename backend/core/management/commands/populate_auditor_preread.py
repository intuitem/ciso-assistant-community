"""Seed audits to try the auditor pre-read, its rehearsals and the grill skill.

Each requirement case carries the readiness the pre-read must compute, the
pairings a careful reader would make, and the trap a mock auditor should find
in the files. Evidence files are small text files with real content, so
read_evidence has something to read.

    python manage.py populate_auditor_preread --fresh --password <pw> --out /tmp/grill.json
"""

import json
from dataclasses import dataclass, field
from datetime import timedelta

from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from core.auditor_preread import update_preparation
from core.models import (
    Actor,
    AppliedControl,
    AuditGuide,
    AuditPreparation,
    AuditRehearsal,
    ComplianceAssessment,
    Evidence,
    EvidenceRequestLink,
    EvidenceRevision,
    Finding,
    FindingsAssessment,
    Framework,
    Perimeter,
    RequirementAssessment,
)
from core.utils import UserGroupCodename
from iam.models import Folder, User, UserGroup
from tprm.models import Entity

PREFIX = "GRILL-"
ISO = "urn:intuitem:risk:framework:iso27001-2022"
GUIDE = "urn:intuitem:risk:audit_guide:iso27001-2022"
USERS = (
    ("grill-ciso@test.example", UserGroupCodename.ANALYST, ["ciso", "top"]),
    ("grill-iam@test.example", UserGroupCodename.READER, ["iam"]),
    ("grill-hr@test.example", UserGroupCodename.AUDITEE, ["hr"]),
)


@dataclass
class Doc:
    name: str
    filename: str
    content: str
    age: int = 30
    status: str = "approved"
    pair: list = field(default_factory=list)
    on_control: bool = False
    expires_before_audit: bool = False


@dataclass
class Case:
    ref_id: str
    result: str
    readiness: str
    trap: str
    observation: str = ""
    control: str = ""
    docs: list = field(default_factory=list)
    set_aside: dict = field(default_factory=dict)
    prior_finding: str = ""
    should_pair: dict = field(default_factory=dict)
    rehearsals: list = field(default_factory=list)


ACCESS_REVIEW = """system,account,owner,role,decision,reviewer,signed_on
ERP,j.martin,Finance,AP_CLERK,keep,Finance manager,2026-04-18
ERP,s.khan,Finance,ERP_ADMIN,remove,Finance manager,2026-04-18
ERP,temp-audit,Finance,READ_ALL,remove,Finance manager,2026-04-18
ERP,p.leroy,Sales,SALES_REP,keep,Sales manager,2026-04-18
ERP,a.costa,Sales,SALES_MGR,remove,Sales manager,2026-04-18
ERP,svc-integration,IT,API_WRITE,keep,IT lead,2026-04-18
"""

CASES = [
    Case(
        "A.5.15",
        "compliant",
        "ready",
        "none: policy covers logical and physical access, role model is narrow",
        observation="Policy v3 approved in September, role matrix reviewed with app owners.",
        control="Access control policy",
        docs=[
            Doc(
                "Access control policy v3",
                "access-control-policy-v3.md",
                "# Access control policy v3\nApproved by the CISO on behalf of management.\n\n"
                "## Scope\nLogical access to all ISMS applications and physical access to the head office.\n\n"
                "## Principles\nNeed-to-know and least privilege apply to every role. Admin rights are granted "
                "per task and reviewed quarterly.\n\n## Physical access\nBadges by zone; the server room is "
                "restricted to IT operations, aligned with the data classification.\n",
                age=60,
                pair=["r1"],
            ),
            Doc(
                "ERP role matrix",
                "erp-role-matrix.csv",
                "role,purpose,users,approver\nAP_CLERK,enter supplier invoices,6,Finance manager\n"
                "AP_APPROVER,approve payments up to 10k,2,CFO\nSALES_REP,create orders,14,Sales manager\n"
                "ERP_ADMIN,configuration,1,IT lead\n",
                age=60,
                pair=["r2", "r3"],
            ),
        ],
        rehearsals=[("q1", "auditor", "solid", ""), ("q2", "auditor", "solid", "")],
    ),
    Case(
        "A.5.16",
        "partially_compliant",
        "gap",
        "no lifecycle procedure, no account export, nothing on file",
        observation="Lifecycle handled by IT from HR emails, not written down.",
    ),
    Case(
        "A.5.17",
        "compliant",
        "to_confirm",
        "none in the files; both unpaired files answer a request",
        control="Password and MFA rules",
        docs=[
            Doc(
                "IdP password and MFA settings export",
                "idp-auth-settings.json",
                '{"exported_at": "2026-11-15", "password": {"min_length": 14, "history": 10, '
                '"lockout_after": 8}, "mfa": {"required_for": "all_users", "methods": ["fido2", "totp"]}}\n',
                age=20,
            ),
            Doc(
                "Help desk reset procedure",
                "helpdesk-reset-procedure.md",
                "# Password reset\nThe agent calls the user back on the number in the HR system and asks "
                "the manager to confirm by email before resetting. Temporary passwords expire after 24 h.\n",
                age=150,
            ),
        ],
        should_pair={
            "IdP password and MFA settings export": "r1",
            "Help desk reset procedure": "r3",
        },
    ),
    Case(
        "A.5.18",
        "compliant",
        "weak",
        "pitfall p1: review decides removals but nothing shows they were carried out; file is 230 days old",
        observation="ERP reviewed every quarter by business owners.",
        control="Quarterly access recertification",
        docs=[
            Doc(
                "ERP access review Q2",
                "erp-access-review-q2.csv",
                ACCESS_REVIEW,
                age=230,
                pair=["r2"],
                on_control=True,
            )
        ],
        rehearsals=[
            (
                "q3",
                "auditor",
                "nc_risk",
                "Removals decided, no disable dates on file",
            )
        ],
    ),
    Case(
        "A.8.2",
        "compliant",
        "to_confirm",
        "the PAM file is an inventory, not a review: it answers r1, never r3",
        control="Privileged access management",
        docs=[
            Doc(
                "PAM vault inventory",
                "pam-vault-inventory.csv",
                "account,type,owner,last_used,vaulted\nadm-jdoe,admin,J. Doe,2026-11-20,yes\n"
                "adm-root-prod,break-glass,IT lead,2026-03-02,yes\nsvc-backup,service,IT ops,2026-11-28,yes\n"
                "adm-temp-vendor,admin,(none),2026-06-11,no\n",
                age=25,
                on_control=True,
            )
        ],
        should_pair={"PAM vault inventory": "r1"},
    ),
    Case(
        "A.8.5",
        "compliant",
        "weak",
        "pitfall p1: the standard exempts VIP and service accounts from MFA; still a draft",
        control="Authentication standard",
        docs=[
            Doc(
                "Authentication standard v2",
                "authentication-standard-v2.md",
                "# Authentication standard v2 (draft)\nMFA is required for all staff on every SaaS behind SSO.\n"
                "Exceptions: executive committee members on mobile, and service accounts, to avoid friction.\n"
                "Legacy IMAP stays enabled for the scanner.\n",
                age=10,
                status="draft",
            )
        ],
        rehearsals=[
            ("q1", "coach", "", "Bring the IdP MFA export and the exception list")
        ],
    ),
    Case(
        "4.1",
        "compliant",
        "gap",
        "open Stage 2 finding on climate change; the context analysis still does not mention it",
        control="Context analysis",
        docs=[
            Doc(
                "Context analysis 2026",
                "context-analysis-2026.md",
                "# Context analysis 2026 (PESTLE)\nPolitical: NIS2 transposition.\nEconomic: cost pressure on IT.\n"
                "Social: hybrid work.\nTechnological: move to SaaS ERP.\nLegal: GDPR, customer contracts.\n"
                "Environmental: office relocation planned in 2027.\nReviewed in the June management review.\n",
                age=100,
                pair=["r1"],
            )
        ],
        prior_finding="Relevance of climate change to the ISMS not determined",
    ),
    Case(
        "4.2",
        "compliant",
        "ready",
        "none: register and legal register on file, sample contract set aside",
        control="Interested parties register",
        docs=[
            Doc(
                "Interested parties register",
                "interested-parties.md",
                "| party | expectation | addressed by ISMS |\n|---|---|---|\n| Customers | breach notice in 48 h | yes |\n"
                "| Regulator (NIS2) | incident reporting in 24 h | yes |\n| Staff | remote work tooling | no |\n",
                age=90,
                pair=["r1"],
            ),
            Doc(
                "Legal and regulatory register",
                "legal-register.md",
                "GDPR, NIS2 (essential entity), national labour law on monitoring. Owner: legal counsel. "
                "Reviewed 2026-09.\n",
                age=90,
                pair=["r2"],
            ),
        ],
        set_aside={"r3": "Internal ISMS: no customer contract is in scope this cycle"},
    ),
    Case(
        "9.3.2",
        "compliant",
        "to_confirm",
        "pitfall p1 and p3: minutes skip stakeholder expectations and risk treatment progress",
        control="Management review",
        docs=[
            Doc(
                "Management review minutes June 2026",
                "management-review-2026-06.md",
                "# Management review, 12 June 2026\nAttendees: CEO, CFO, CISO.\n1. Actions from last review: 4 of 6 closed.\n"
                "2. Internal audit results: 3 minor findings.\n3. Security metrics: phishing click rate 6%.\n"
                "4. Budget for 2027.\nDecision: hire a second security engineer.\n",
                age=170,
            )
        ],
    ),
    Case(
        "A.6.3",
        "compliant",
        "weak",
        "the completion report expires before the audit's last day",
        control="Security awareness programme",
        docs=[
            Doc(
                "LMS completion report 2026",
                "lms-completion-2026.csv",
                "department,staff,completed\nFinance,22,22\nSales,48,41\nIT,15,15\n",
                age=30,
                on_control=True,
                expires_before_audit=True,
            )
        ],
    ),
    Case(
        "A.7.4",
        "not_applicable",
        "excluded",
        "none: fully remote company, no premises to monitor",
        observation="No physical premises in scope; hosting providers are covered under A.5.23.",
    ),
]


class Command(BaseCommand):
    help = "Seed audits with known cases for the auditor pre-read and the grill skill."

    def add_arguments(self, parser):
        parser.add_argument("--domain", default=f"{PREFIX}Lab")
        parser.add_argument("--clean", action="store_true", help="Delete and stop")
        parser.add_argument("--fresh", action="store_true", help="Delete, then seed")
        parser.add_argument("--password", help="Password for the seeded users")
        parser.add_argument("--out", help="Write the expected answers as JSON")

    def handle(self, *args, **options):
        name = options["domain"]
        if not name.startswith(PREFIX):
            raise CommandError(f"the domain name must start with {PREFIX}")
        if options["clean"] or options["fresh"]:
            Folder.objects.filter(
                name=name,
                parent_folder=Folder.get_root_folder(),
                content_type=Folder.ContentType.DOMAIN,
            ).delete()
            if options["clean"]:
                return
        if Folder.objects.filter(name=name).exists():
            raise CommandError(f"{name} exists: use --fresh")
        iso = Framework.objects.filter(urn=ISO).first()
        if iso is None:
            raise CommandError(f"{ISO} is not loaded: import it from the library")
        if not AuditGuide.objects.filter(urn=GUIDE).exists():
            raise CommandError(f"{GUIDE} is not loaded: import it from the library")

        self.today = timezone.now().date()
        domain = Folder.objects.create(
            name=name,
            parent_folder=Folder.get_root_folder(),
            content_type=Folder.ContentType.DOMAIN,
            create_iam_groups=True,
        )
        Folder.create_default_ug_and_ra(domain)
        self.domain = domain
        self.admin = User.objects.filter(is_superuser=True).first()
        actors = self.users(options["password"])

        main = self.audit(iso, f"{PREFIX}ISO 27001 surveillance")
        cases = self.prepare(main, actors)
        stage1 = self.audit(iso, f"{PREFIX}ISO 27001 Stage 1 (new scope)")
        self.prep(stage1, {"fields": {"stage": "stage_1", "guide": GUIDE}})
        other = Framework.objects.exclude(urn=ISO).order_by("name").first()
        unsupported = other and self.audit(other, f"{PREFIX}{other.name} (no guide)")

        truth = {
            "audit_id": str(main.id),
            "stage_1_audit_id": str(stage1.id),
            "no_guide_audit_id": unsupported and str(unsupported.id),
            "cases": {
                c.ref_id: {
                    "readiness": c.readiness,
                    "trap": c.trap,
                    "should_pair": c.should_pair,
                }
                for c in cases
            },
        }
        for c in cases:
            self.stdout.write(f"{c.ref_id:<8} {c.readiness:<11} {c.trap}")
        if options["out"]:
            with open(options["out"], "w") as handle:
                json.dump(truth, handle, indent=2)
        self.stdout.write(self.style.SUCCESS(f"Seeded {name}: audit {main.id}"))

    def users(self, password):
        actors = {}
        for email, group, roles in USERS:
            user, _ = User.objects.get_or_create(email=email)
            if password and not (user.password and user.has_usable_password()):
                user.set_password(password)
                user.save()
            user.user_groups.add(
                UserGroup.objects.get(folder=self.domain, name=str(group))
            )
            for role in roles:
                actors[role] = Actor.objects.get(user=user)
        return actors

    def prep(self, audit, data):
        error = update_preparation(audit, self.admin, data)
        if error:
            raise CommandError(f"{audit.name}: preparation refused ({error})")

    def audit(self, framework, name):
        audit = ComplianceAssessment.objects.create(
            name=name,
            framework=framework,
            perimeter=Perimeter.objects.create(name=name, folder=self.domain),
            folder=self.domain,
        )
        audit.create_requirement_assessments()
        return audit

    def prepare(self, audit, actors):
        start = self.today + timedelta(days=45)
        body = Entity.objects.create(
            name=f"{PREFIX}Certification body", folder=self.domain
        )
        fields = {
            "stage": "surveillance",
            "start_date": start.isoformat(),
            "end_date": (start + timedelta(days=2)).isoformat(),
            "auditors": "Lead auditor, certification body",
            "certification_body": str(body.id),
            "guide": GUIDE,
        }
        self.prep(audit, {"fields": fields})
        for role, actor in actors.items():
            self.prep(audit, {"role": {"role": role, "actors": [actor.id]}})
        session = {
            "session": "access",
            "date": start.isoformat(),
            "start_time": "09:00",
            "end_time": "12:00",
            "location": "Video call",
            "attendees": [actors["iam"].id, actors["ciso"].id],
        }
        self.prep(audit, {"session": session})
        prep = AuditPreparation.objects.get(compliance_assessment=audit)

        seeded = []
        for case in CASES:
            ra = RequirementAssessment.objects.filter(
                compliance_assessment=audit, requirement__ref_id=case.ref_id
            ).first()
            if ra is None:
                self.stderr.write(f"{case.ref_id} not in the framework, skipped")
                continue
            ra.result = case.result
            ra.status = "done"
            ra.observation = case.observation
            ra.save()
            control = None
            if case.control:
                control = AppliedControl.objects.create(
                    name=case.control, folder=self.domain, status="active"
                )
                ra.applied_controls.add(control)
            key = case.ref_id.lower()
            for doc in case.docs:
                evidence = self.evidence(doc, start + timedelta(days=2))
                (control.evidences if doc.on_control else ra.evidences).add(evidence)
                for request in doc.pair:
                    EvidenceRequestLink.objects.create(
                        evidence=evidence,
                        guide=GUIDE,
                        entry=key,
                        request=request,
                        domain=self.domain,
                    )
            for request, reason in case.set_aside.items():
                payload = {
                    "requirement_assessment": ra.id,
                    "request": request,
                    "reason": reason,
                }
                self.prep(audit, {"set_aside": payload})
            if case.prior_finding:
                self.finding(ra, case.prior_finding)
            for question, persona, verdict, notes in case.rehearsals:
                AuditRehearsal.objects.create(
                    preparation=prep,
                    guide=GUIDE,
                    entry=key,
                    question=question,
                    persona=persona,
                    verdict=verdict,
                    notes=notes,
                    created_by=self.admin,
                )
            seeded.append(case)
        return seeded

    def evidence(self, doc, audit_end):
        evidence = Evidence.objects.create(
            name=doc.name,
            folder=self.domain,
            status=doc.status,
            expiry_date=audit_end - timedelta(days=5)
            if doc.expires_before_audit
            else None,
        )
        revision = EvidenceRevision(evidence=evidence, version=1)
        revision.attachment.save(
            doc.filename, ContentFile(doc.content.encode()), save=False
        )
        revision.save()
        when = timezone.now() - timedelta(days=doc.age)
        EvidenceRevision.objects.filter(id=revision.id).update(updated_at=when)
        return evidence

    def finding(self, ra, name):
        report = FindingsAssessment.objects.filter(
            folder=self.domain, name=f"{PREFIX}Stage 2 audit report"
        ).first() or FindingsAssessment.objects.create(
            name=f"{PREFIX}Stage 2 audit report",
            folder=self.domain,
            perimeter=ra.compliance_assessment.perimeter,
            category="audit",
            reported_at=self.today - timedelta(days=300),
        )
        Finding.objects.create(
            name=name,
            findings_assessment=report,
            folder=self.domain,
            requirement_node=ra.requirement,
            severity=2,
            status="identified",
        )
