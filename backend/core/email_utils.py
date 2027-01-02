"""
Email template utilities for CISO Assistant
"""

import re
import markdown
from pathlib import Path
from string import Template
from typing import Dict, Optional
from django.conf import settings
from django.utils.formats import date_format as django_date_format
from django.utils.html import escape as html_escape
from django.utils.translation import get_language, override
from core.utils import yaml_safe_load
from global_settings.models import GlobalSettings
from iam.models import User, default_date_format, default_language
import structlog

logger = structlog.getLogger(__name__)


class MarkdownSafe(str):
    """
    A string subclass that signals to render_email_template() that
    this value already contains Markdown formatting (e.g. links) and
    should NOT be HTML-escaped before Markdown conversion.
    """

    pass


class MarkdownPlainText(str):
    """
    A string subclass for untrusted plain text: HTML-escaped and with
    Markdown inline metacharacters encoded as HTML character references
    before Markdown conversion so it cannot inject links or formatting.
    """

    pass


_MARKDOWN_INLINE_RE = re.compile(r"[\\\[\]()*_`!~]|(?<!&)#")


def _escape_markdown_inline(value: str) -> str:
    escaped = html_escape(value)
    return _MARKDOWN_INLINE_RE.sub(lambda m: f"&#{ord(m.group(0))};", escaped)


TEMPLATE_BASE_PATH = Path(__file__).parent / "templates" / "emails"

_DAY_UNITS = {
    "de": ("Tag", "Tagen"),
    "en": ("day", "days"),
    "fr": ("jour", "jours"),
    "hu": ("nap", "nap"),
    "nl": ("dag", "dagen"),
    "pt": ("dia", "dias"),
    "zh": ("天", "天"),
    "id": ("hari", "hari"),
    "es": ("día", "días"),
    "it": ("giorno", "giorni"),
    "ro": ("zi", "zile"),
    "tr": ("gün", "gün"),
    "ko": ("일", "일"),
    "lt": ("diena", "dienos"),
    "cs": ("den", "dny"),
    "uk": ("день", "дні"),
    "hr": ("dan", "dana"),
    "sl": ("dan", "dni"),
    "sv": ("dag", "dagar"),
    "da": ("dag", "dage"),
    "pl": ("dzień", "dni"),
    "ar": ("يوم", "أيام"),
    "el": ("ημέρα", "ημέρες"),
    "sk": ("deň", "dni"),
    "nb": ("dag", "dager"),
    "et": ("päev", "päeva"),
}

_ASSIGNMENT_DECISIONS = {
    "de": {
        "closed": "geschlossen",
        "reopened": "erneut geöffnet",
        "changes_requested": "zur Überarbeitung zurückgegeben",
    },
    "en": {
        "closed": "closed",
        "reopened": "reopened",
        "changes_requested": "returned with changes requested",
    },
    "fr": {
        "closed": "clôturée",
        "reopened": "rouverte",
        "changes_requested": "renvoyée avec des modifications demandées",
    },
    "hu": {
        "closed": "Lezárva",
        "reopened": "Újranyitva",
        "changes_requested": "Módosításra visszaküldve",
    },
    "nl": {
        "closed": "gesloten",
        "reopened": "heropend",
        "changes_requested": "teruggestuurd met gevraagde wijzigingen",
    },
    "pt": {
        "closed": "fechada",
        "reopened": "reaberta",
        "changes_requested": "devolvida com alterações solicitadas",
    },
    "zh": {
        "closed": "已关闭",
        "reopened": "已重新打开",
        "changes_requested": "已退回并要求修改",
    },
    "id": {
        "closed": "ditutup",
        "reopened": "dibuka kembali",
        "changes_requested": "dikembalikan dengan permintaan perubahan",
    },
    "es": {
        "closed": "cerrada",
        "reopened": "reabierta",
        "changes_requested": "devuelta con cambios solicitados",
    },
    "it": {
        "closed": "chiuso",
        "reopened": "riaperto",
        "changes_requested": "restituito con richiesta di modifiche",
    },
    "ro": {
        "closed": "închis",
        "reopened": "redeschis",
        "changes_requested": "returnat cu modificări solicitate",
    },
    "tr": {
        "closed": "Kapandı",
        "reopened": "Yeniden açıldı",
        "changes_requested": "Değişiklik istendi",
    },
    "ko": {
        "closed": "종료됨",
        "reopened": "재개됨",
        "changes_requested": "변경 요청됨",
    },
    "lt": {
        "closed": "Uždarytas",
        "reopened": "Vėl atidarytas",
        "changes_requested": "Pakeitimas paprašytas",
    },
    "cs": {
        "closed": "Uzavřeno",
        "reopened": "Znovu otevřeno",
        "changes_requested": "Požadována změna",
    },
    "uk": {
        "closed": "Закрито",
        "reopened": "Повторно відкрито",
        "changes_requested": "Запитано зміни",
    },
    "hr": {
        "closed": "Zatvoreno",
        "reopened": "Ponovno otvoreno",
        "changes_requested": "Zatražena izmjena",
    },
    "sl": {
        "closed": "Zaprto",
        "reopened": "Ponovno odprto",
        "changes_requested": "Zahtevana sprememba",
    },
    "sv": {
        "closed": "Stängd",
        "reopened": "Återöppnad",
        "changes_requested": "Ändring begärd",
    },
    "da": {
        "closed": "Lukket",
        "reopened": "Genåbnet",
        "changes_requested": "Ændring anmodet",
    },
    "pl": {
        "closed": "Zamknięty",
        "reopened": "Ponownie otwarty",
        "changes_requested": "Poproszono o zmianę",
    },
    "ar": {
        "closed": "مغلق",
        "reopened": "تمت إعادة الفتح",
        "changes_requested": "طُلب تعديل",
    },
    "el": {
        "closed": "Κλειστό",
        "reopened": "Άνοιξε ξανά",
        "changes_requested": "Ζητήθηκε αλλαγή",
    },
    "sk": {
        "closed": "Zatvorené",
        "reopened": "Znovu otvorené",
        "changes_requested": "Požadovaná zmena",
    },
    "nb": {
        "closed": "Lukket",
        "reopened": "Gjenåpnet",
        "changes_requested": "Endring forespurt",
    },
    "et": {
        "closed": "Suletud",
        "reopened": "Taasavatud",
        "changes_requested": "Muudatused taotletud",
    },
}

# shortcut: state labels copied from the paraglide catalogs (same keys), drop once the
# backend can read frontend/messages.
_STATE_LABELS = {
    "de": {
        "accepted": "Akzeptiert",
        "approved": "Genehmigt",
        "rejected": "Abgelehnt",
        "revoked": "Widerrufen",
        "change_requested": "Änderung angefordert",
        "published": "Veröffentlicht",
        "validated": "Validiert",
    },
    "en": {
        "accepted": "Accepted",
        "approved": "Approved",
        "rejected": "Rejected",
        "revoked": "Revoked",
        "change_requested": "Change requested",
        "published": "Published",
        "validated": "Validated",
    },
    "fr": {
        "accepted": "Accepté",
        "approved": "Approuvé",
        "rejected": "Rejeté",
        "revoked": "Révoqué",
        "change_requested": "Modification demandée",
        "published": "Publiée",
        "validated": "Validé",
    },
    "hu": {
        "accepted": "Elfogadva",
        "approved": "Jóváhagyva",
        "rejected": "Elutasítva",
        "revoked": "Visszavonva",
        "change_requested": "Változtatás kérve",
        "published": "Közzétéve",
        "validated": "Validált",
    },
    "nl": {
        "accepted": "Geaccepteerd",
        "approved": "Goedgekeurd",
        "rejected": "Afgewezen",
        "revoked": "Ingetrokken",
        "change_requested": "Wijziging aangevraagd",
        "published": "Gepubliceerd",
        "validated": "Gevalideerd",
    },
    "pt": {
        "accepted": "Aceito",
        "approved": "Aprovado",
        "rejected": "Rejeitado",
        "revoked": "Revogado",
        "change_requested": "Alteração solicitada",
        "published": "Publicado",
        "validated": "Validado",
    },
    "zh": {
        "accepted": "已接受",
        "approved": "已批准",
        "rejected": "已拒绝",
        "revoked": "已撤销",
        "change_requested": "已要求变更",
        "published": "已发布",
        "validated": "已验证",
    },
    "id": {
        "accepted": "Diterima",
        "approved": "Disetujui",
        "rejected": "Ditolak",
        "revoked": "Dicabut",
        "change_requested": "Perubahan diminta",
        "published": "Diterbitkan",
        "validated": "Divalidasi",
    },
    "es": {
        "accepted": "Aceptado",
        "approved": "Aprobado",
        "rejected": "Rechazado",
        "revoked": "Revocado",
        "change_requested": "Cambio solicitado",
        "published": "Publicado",
        "validated": "Validado",
    },
    "it": {
        "accepted": "Accettato",
        "approved": "Approvato",
        "rejected": "Rifiutato",
        "revoked": "Revocato",
        "change_requested": "Modifica richiesta",
        "published": "Pubblicato",
        "validated": "Validato",
    },
    "ro": {
        "accepted": "Acceptat",
        "approved": "Aprobat",
        "rejected": "Respins",
        "revoked": "Revocat",
        "change_requested": "Modificare solicitată",
        "published": "Publicat",
        "validated": "Validat",
    },
    "tr": {
        "accepted": "Kabul edildi",
        "approved": "Onaylandı",
        "rejected": "Reddedildi",
        "revoked": "İptal Edildi",
        "change_requested": "Değişiklik istendi",
        "published": "Yayımlandı",
        "validated": "Doğrulandı",
    },
    "ko": {
        "accepted": "승인됨",
        "approved": "승인됨",
        "rejected": "거부됨",
        "revoked": "철회됨",
        "change_requested": "변경 요청됨",
        "published": "게시됨",
        "validated": "검증됨",
    },
    "lt": {
        "accepted": "Priimta",
        "approved": "Patvirtinta",
        "rejected": "Atmesta",
        "revoked": "Atšaukta",
        "change_requested": "Pakeitimas paprašytas",
        "published": "Publikuota",
        "validated": "Validuota",
    },
    "cs": {
        "accepted": "Akceptováno",
        "approved": "Schváleno",
        "rejected": "Odmítnuto",
        "revoked": "Odebráno",
        "change_requested": "Požadována změna",
        "published": "Publikováno",
        "validated": "Ověřeno",
    },
    "uk": {
        "accepted": "Прийнято",
        "approved": "Схвалено",
        "rejected": "Відхилено",
        "revoked": "Скасовано",
        "change_requested": "Запитано зміни",
        "published": "Опубліковано",
        "validated": "Затверджено",
    },
    "hr": {
        "accepted": "Prihvaćeno",
        "approved": "Odobreno",
        "rejected": "Odbijeno",
        "revoked": "Opozvano",
        "change_requested": "Zatražena izmjena",
        "published": "Objavljeno",
        "validated": "Validirano",
    },
    "sl": {
        "accepted": "Sprejeto",
        "approved": "Odobreno",
        "rejected": "Zavrnjeno",
        "revoked": "Preklicano",
        "change_requested": "Zahtevana sprememba",
        "published": "Objavljeno",
        "validated": "Potrjeno",
    },
    "sv": {
        "accepted": "Accepterad",
        "approved": "Godkänd",
        "rejected": "Avvisad",
        "revoked": "Återkallad",
        "change_requested": "Ändring begärd",
        "published": "Publicerad",
        "validated": "Validerad",
    },
    "da": {
        "accepted": "Accepteret",
        "approved": "Godkendt",
        "rejected": "Afvist",
        "revoked": "Tilbagekaldt",
        "change_requested": "Ændring anmodet",
        "published": "Udgivet",
        "validated": "Valideret",
    },
    "pl": {
        "accepted": "Zaakceptowane",
        "approved": "Zatwierdzony",
        "rejected": "Odrzucono",
        "revoked": "Cofnięto",
        "change_requested": "Poproszono o zmianę",
        "published": "Opublikowana",
        "validated": "Zwalidowany",
    },
    "ar": {
        "accepted": "مقبول",
        "approved": "مُوافق عليه",
        "rejected": "تم الرفض",
        "revoked": "تم الإلغاء",
        "change_requested": "طُلب تعديل",
        "published": "منشورة",
        "validated": "مُصادق عليه",
    },
    "el": {
        "accepted": "Αποδεκτό",
        "approved": "Εγκρίθηκε",
        "rejected": "Απορρίφθηκε",
        "revoked": "Ανακλήθηκε",
        "change_requested": "Ζητήθηκε αλλαγή",
        "published": "Δημοσιευμένο",
        "validated": "Επικυρωμένο",
    },
    "sk": {
        "accepted": "Prijaté",
        "approved": "Schválené",
        "rejected": "Odmietnuté",
        "revoked": "Odvolané",
        "change_requested": "Požadovaná zmena",
        "published": "Zverejnené",
        "validated": "Schválené",
    },
    "nb": {
        "accepted": "Akseptert",
        "approved": "Godkjent",
        "rejected": "Avvist",
        "revoked": "Tilbakekalt",
        "change_requested": "Endring forespurt",
        "published": "Publisert",
        "validated": "Godkjent",
    },
    "et": {
        "accepted": "Vastu võetud",
        "approved": "Kinnitatud",
        "rejected": "Tagasi lükatud",
        "revoked": "Tühistatud",
        "change_requested": "Muudatused taotletud",
        "published": "Publitseeritud",
        "validated": "Valideeritud",
    },
}

# shortcut: model names copied from the paraglide catalogs (same keys), drop once the
# backend can read frontend/messages. test_object_assignment checks they still match.
_MODEL_LABELS = {
    "de": {
        "asset": "Asset",
        "businessImpactAnalysis": "BIA",
        "contract": "Vertrag",
        "dataBreach": "Datenpanne",
        "ebiosRmStudy": "EBIOS RM-Studie",
        "documentContainer": "Dokument",
        "entityAssessment": "Entitätsbewertung",
        "evidence": "Nachweis",
        "finding": "Feststellung",
        "findingsAssessment": "Prüfmappe",
        "metricInstance": "Messwert",
        "organisationObjective": "Ziel",
        "postureAssessment": "Sicherheitsstatus",
        "processing": "Verarbeitung",
        "quantitativeRiskScenario": "CRQ-Szenario",
        "quantitativeRiskStudy": "CRQ-Studie",
        "riskAssessment": "Risikobewertung",
        "rightRequest": "Anfrage",
        "solution": "Lösung",
    },
    "en": {
        "asset": "Asset",
        "businessImpactAnalysis": "Business Impact Analysis",
        "contract": "Contract",
        "dataBreach": "Data Breach",
        "ebiosRmStudy": "EBIOS RM study",
        "documentContainer": "Document",
        "entityAssessment": "Entity assessment",
        "evidence": "Evidence",
        "finding": "Finding",
        "findingsAssessment": "Findings binder",
        "metricInstance": "Metric Instance",
        "organisationObjective": "Objective",
        "postureAssessment": "Technical posture",
        "processing": "Processing",
        "quantitativeRiskScenario": "CRQ scenario",
        "quantitativeRiskStudy": "CRQ Study",
        "riskAssessment": "Risk assessment",
        "rightRequest": "Right Request",
        "solution": "Solution",
    },
    "fr": {
        "asset": "Actif",
        "businessImpactAnalysis": "Bilan d'Impact sur l'Activité",
        "contract": "Contrat",
        "dataBreach": "Violation de données",
        "ebiosRmStudy": "Étude EBIOS RM",
        "documentContainer": "Document",
        "entityAssessment": "Évaluation de l'entité",
        "evidence": "Preuve",
        "finding": "Constat",
        "findingsAssessment": "Classeur de constats",
        "metricInstance": "Instance de métrique",
        "organisationObjective": "Objectif",
        "postureAssessment": "Posture technique",
        "processing": "Traitement",
        "quantitativeRiskScenario": "CRQ - Scénario",
        "quantitativeRiskStudy": "CRQ - Étude",
        "riskAssessment": "Analyse de risque",
        "rightRequest": "Exercice de droit",
        "solution": "Solution",
    },
    "hu": {
        "asset": "Eszköz",
        "businessImpactAnalysis": "Üzleti hatáselemzés",
        "contract": "Szerződés",
        "dataBreach": "Adatvédelmi incidens",
        "ebiosRmStudy": "EBIOS RM tanulmány",
        "documentContainer": "Dokumentum",
        "entityAssessment": "Szervezetértékelés",
        "evidence": "Bizonyíték",
        "finding": "Megállapítás",
        "findingsAssessment": "Megállapításgyűjtő",
        "metricInstance": "Metrikapéldány",
        "organisationObjective": "Célkitűzés",
        "postureAssessment": "Technikai helyzetkép",
        "processing": "Adatkezelés",
        "quantitativeRiskScenario": "CRQ-forgatókönyv",
        "quantitativeRiskStudy": "CRQ-tanulmány",
        "riskAssessment": "Kockázatértékelés",
        "rightRequest": "Érintetti kérelem",
        "solution": "Megoldás",
    },
    "nl": {
        "asset": "Middel",
        "businessImpactAnalysis": "Bedrijfsimpactanalyse",
        "contract": "Contract",
        "dataBreach": "Datalek",
        "ebiosRmStudy": "EBIOS RM-studie",
        "documentContainer": "Document",
        "entityAssessment": "Entiteitsbeoordeling",
        "evidence": "Bewijs",
        "finding": "Bevinding",
        "findingsAssessment": "Follow-up",
        "metricInstance": "Metriek instantie",
        "organisationObjective": "Doelstelling",
        "postureAssessment": "Technische staat",
        "processing": "Verwerking",
        "quantitativeRiskScenario": "KRB-scenario",
        "quantitativeRiskStudy": "KRB-studie",
        "riskAssessment": "Risicobeoordeling",
        "rightRequest": "Verzoek",
        "solution": "Oplossing",
    },
    "pt": {
        "asset": "Ativo",
        "businessImpactAnalysis": "Análise de Impacto nos Negócios",
        "contract": "Contrato",
        "dataBreach": "Incidente de dados",
        "ebiosRmStudy": "Estudo EBIOS RM",
        "documentContainer": "Documento",
        "entityAssessment": "Avaliação de entidade",
        "evidence": "Evidência",
        "finding": "Achado",
        "findingsAssessment": "Acompanhamento",
        "metricInstance": "Instância de métrica",
        "organisationObjective": "Objetivo",
        "postureAssessment": "Postura técnica",
        "processing": "Tratamento",
        "quantitativeRiskScenario": "Cenário CRQ",
        "quantitativeRiskStudy": "Estudo CRQ",
        "riskAssessment": "Avaliação de risco",
        "rightRequest": "Requisição",
        "solution": "Solução",
    },
    "zh": {
        "asset": "资产",
        "businessImpactAnalysis": "业务影响分析",
        "contract": "合同",
        "dataBreach": "数据泄露",
        "ebiosRmStudy": "EBIOS RM研究",
        "documentContainer": "文档",
        "entityAssessment": "实体评估",
        "evidence": "证据",
        "finding": "发现",
        "findingsAssessment": "跟踪",
        "metricInstance": "指标实例",
        "organisationObjective": "目标",
        "postureAssessment": "技术态势",
        "processing": "数据处理",
        "quantitativeRiskScenario": "定量风险场景",
        "quantitativeRiskStudy": "定量风险研究",
        "riskAssessment": "风险评估",
        "rightRequest": "权利请求",
        "solution": "解决方案",
    },
    "id": {
        "asset": "Aset",
        "businessImpactAnalysis": "Analisis Dampak Bisnis",
        "contract": "Kontrak",
        "dataBreach": "Kegagalan pelindungan data",
        "ebiosRmStudy": "Studi EBIOS RM",
        "documentContainer": "Dokumen",
        "entityAssessment": "Penilaian entitas",
        "evidence": "Bukti",
        "finding": "Temuan",
        "findingsAssessment": "Berkas temuan",
        "metricInstance": "Instans metrik",
        "organisationObjective": "Sasaran",
        "postureAssessment": "Postur teknis",
        "processing": "Pemrosesan",
        "quantitativeRiskScenario": "Skenario CRQ",
        "quantitativeRiskStudy": "Studi CRQ",
        "riskAssessment": "Penilaian risiko",
        "rightRequest": "Permintaan hak",
        "solution": "Solusi",
    },
    "es": {
        "asset": "Activo",
        "businessImpactAnalysis": "Análisis de Impacto al Negocio",
        "contract": "Contrato",
        "dataBreach": "Violación de Datos",
        "ebiosRmStudy": "Estudio EBIOS RM",
        "documentContainer": "Documento",
        "entityAssessment": "Evaluación de entidades",
        "evidence": "Evidencia",
        "finding": "Hallazgo",
        "findingsAssessment": "Seguimiento",
        "metricInstance": "Instancia de métrica",
        "organisationObjective": "Objetivo",
        "postureAssessment": "Postura técnica",
        "processing": "Procesamiento",
        "quantitativeRiskScenario": "Escenario CRQ",
        "quantitativeRiskStudy": "Estudio CRQ",
        "riskAssessment": "Evaluación de riesgos",
        "rightRequest": "Solicitud",
        "solution": "Solución",
    },
    "it": {
        "asset": "Asset",
        "businessImpactAnalysis": "Analisi di impatto aziendale",
        "contract": "Contratto",
        "dataBreach": "Violazione dei dati",
        "ebiosRmStudy": "Studio EBIOS RM",
        "documentContainer": "Documento",
        "entityAssessment": "Valutazione entità",
        "evidence": "Evidenza",
        "finding": "Rilievo",
        "findingsAssessment": "Follow-up",
        "metricInstance": "Istanza di una metrica",
        "organisationObjective": "Obiettivo",
        "postureAssessment": "Postura tecnica",
        "processing": "Trattamento",
        "quantitativeRiskScenario": "Scenario CRQ",
        "quantitativeRiskStudy": "Studio CRQ",
        "riskAssessment": "Valutazione del rischio",
        "rightRequest": "Richiesta",
        "solution": "Soluzione",
    },
    "ro": {
        "asset": "Activ",
        "businessImpactAnalysis": "Analiza impactului asupra activității",
        "contract": "Contract",
        "dataBreach": "Încălcare a securității datelor",
        "ebiosRmStudy": "Studiu EBIOS RM",
        "documentContainer": "Document",
        "entityAssessment": "Evaluarea entității",
        "evidence": "Dovadă",
        "finding": "Constatare",
        "findingsAssessment": "Dosar de constatări",
        "metricInstance": "Instanță de metrică",
        "organisationObjective": "Obiectiv",
        "postureAssessment": "Postură tehnică",
        "processing": "Prelucrare",
        "quantitativeRiskScenario": "Scenariu CRQ",
        "quantitativeRiskStudy": "Studiu CRQ",
        "riskAssessment": "Evaluare a riscului",
        "rightRequest": "Cerere de exercitare a drepturilor",
        "solution": "Soluție",
    },
    "tr": {
        "asset": "Varlık",
        "businessImpactAnalysis": "İş Etkisi Analizi",
        "contract": "Sözleşme",
        "dataBreach": "Kişisel veri ihlali",
        "ebiosRmStudy": "EBIOS RM çalışması",
        "documentContainer": "Belge",
        "entityAssessment": "Kuruluş değerlendirmesi",
        "evidence": "Kanıt",
        "finding": "Bulgular",
        "findingsAssessment": "Takip",
        "metricInstance": "Metrik örneği",
        "organisationObjective": "Hedef",
        "postureAssessment": "Teknik duruş",
        "processing": "İşleme",
        "quantitativeRiskScenario": "CRQ senaryosu",
        "quantitativeRiskStudy": "CRQ çalışması",
        "riskAssessment": "Risk değerlendirmesi",
        "rightRequest": "Hak talebi",
        "solution": "Çözüm",
    },
    "ko": {
        "asset": "자산",
        "businessImpactAnalysis": "비즈니스 영향 분석",
        "contract": "계약",
        "dataBreach": "개인정보 침해 사고",
        "ebiosRmStudy": "EBIOS RM 연구",
        "documentContainer": "문서",
        "entityAssessment": "엔터티 평가",
        "evidence": "증적",
        "finding": "발견 사항",
        "findingsAssessment": "후속 조치",
        "metricInstance": "지표 인스턴스",
        "organisationObjective": "목표",
        "postureAssessment": "기술 보안 태세",
        "processing": "처리 활동",
        "quantitativeRiskScenario": "CRQ 시나리오",
        "quantitativeRiskStudy": "CRQ 연구",
        "riskAssessment": "위험 평가",
        "rightRequest": "권리 요청",
        "solution": "솔루션",
    },
    "lt": {
        "asset": "Turtas",
        "businessImpactAnalysis": "Verslo poveikio analizė",
        "contract": "Sutartis",
        "dataBreach": "Asmens duomenų saugumo pažeidimas",
        "ebiosRmStudy": "EBIOS RM studija",
        "documentContainer": "Dokumentas",
        "entityAssessment": "Subjekto vertinimas",
        "evidence": "Įrodymas",
        "finding": "Išvada",
        "findingsAssessment": "Stebėjimas",
        "metricInstance": "Metrikos egzempliorius",
        "organisationObjective": "Tikslas",
        "postureAssessment": "Techninė būklė",
        "processing": "Apdorojimas",
        "quantitativeRiskScenario": "KRK scenarijus",
        "quantitativeRiskStudy": "KRK tyrimas",
        "riskAssessment": "Rizikos vertinimas",
        "rightRequest": "Prašymas dėl teisių",
        "solution": "Sprendimas",
    },
    "cs": {
        "asset": "Aktivum",
        "businessImpactAnalysis": "Analýza dopadů na podnikání (BIA)",
        "contract": "Smlouva",
        "dataBreach": "Porušení zabezpečení OÚ",
        "ebiosRmStudy": "EBIOS RM studie",
        "documentContainer": "Dokument",
        "entityAssessment": "Hodnocení entity",
        "evidence": "Důkaz",
        "finding": "Zjištění",
        "findingsAssessment": "Sledování (Follow-up)",
        "metricInstance": "Instance metriky",
        "organisationObjective": "Cíl",
        "postureAssessment": "Technický stav bezpečnosti",
        "processing": "Zpracování",
        "quantitativeRiskScenario": "Scénář CRQ",
        "quantitativeRiskStudy": "Studie CRQ",
        "riskAssessment": "Analýza rizik",
        "rightRequest": "Žádost o uplatnění práv",
        "solution": "Řešení",
    },
    "uk": {
        "asset": "Актив",
        "businessImpactAnalysis": "Аналіз впливу на бізнес (ВІА)",
        "contract": "Контракт",
        "dataBreach": "Витік даних",
        "ebiosRmStudy": "Дослідження EBIOS RM",
        "documentContainer": "Документ",
        "entityAssessment": "Оцінка об'єкта",
        "evidence": "Докази",
        "finding": "Знахідка",
        "findingsAssessment": "Подальша дія",
        "metricInstance": "Екземпляр метрики",
        "organisationObjective": "Ціль",
        "postureAssessment": "Технічна постава",
        "processing": "Обробка",
        "quantitativeRiskScenario": "Сценарій CRQ",
        "quantitativeRiskStudy": "Дослідження CRQ",
        "riskAssessment": "Оцінка ризиків",
        "rightRequest": "Запит на реалізацію права",
        "solution": "Рішення",
    },
    "hr": {
        "asset": "Imovina",
        "businessImpactAnalysis": "Analiza utjecaja na poslovanje",
        "contract": "Ugovor",
        "dataBreach": "Proboj podataka",
        "ebiosRmStudy": "EBIOS RM istraživanje",
        "documentContainer": "Dokument",
        "entityAssessment": "Procjena entiteta",
        "evidence": "Dokaz",
        "finding": "Nalaz",
        "findingsAssessment": "Praćenje",
        "metricInstance": "Instanca metrike",
        "organisationObjective": "Ciljevi",
        "postureAssessment": "Tehničko stanje",
        "processing": "Obrada",
        "quantitativeRiskScenario": "Scenarij kvantitativnog rizika",
        "quantitativeRiskStudy": "Kvantitativna procjena rizika",
        "riskAssessment": "Procjena rizika",
        "rightRequest": "Zahtjev na pravo",
        "solution": "Rješenje",
    },
    "sl": {
        "asset": "Sredstvo",
        "businessImpactAnalysis": "Ocena vpliva na poslovanje (BIA)",
        "contract": "Pogodba",
        "dataBreach": "Kršitev varstva podatkov",
        "ebiosRmStudy": "Študija EBIOS RM",
        "documentContainer": "Dokument",
        "entityAssessment": "Ocena subjekta",
        "evidence": "Dokaz",
        "finding": "Ugotovitev",
        "findingsAssessment": "Spremljanje",
        "metricInstance": "Pojavitev metrike",
        "organisationObjective": "Cilj",
        "postureAssessment": "Tehnična varnostna drža",
        "processing": "Obdelava",
        "quantitativeRiskScenario": "CRQ scenarij",
        "quantitativeRiskStudy": "Študija CRQ",
        "riskAssessment": "Ocena tveganja",
        "rightRequest": "Zahteva po pravici",
        "solution": "Rešitev",
    },
    "sv": {
        "asset": "Tillgång",
        "businessImpactAnalysis": "Konsekvensanalys (BIA)",
        "contract": "Avtal",
        "dataBreach": "Personuppgiftsincident",
        "ebiosRmStudy": "EBIOS RM-studie",
        "documentContainer": "Dokument",
        "entityAssessment": "Entitetsbedömning",
        "evidence": "Bevis",
        "finding": "Avvikelse",
        "findingsAssessment": "Avvikelsemapp",
        "metricInstance": "Måttinstans",
        "organisationObjective": "Mål",
        "postureAssessment": "Teknisk säkerhetsstatus",
        "processing": "Behandling",
        "quantitativeRiskScenario": "CRQ-scenario",
        "quantitativeRiskStudy": "CRQ-studie",
        "riskAssessment": "Riskbedömning",
        "rightRequest": "Begäran om rättigheter",
        "solution": "Lösning",
    },
    "da": {
        "asset": "Aktiv",
        "businessImpactAnalysis": "Forretningskonsekvensanalyse (BIA)",
        "contract": "Kontrakt",
        "dataBreach": "Brud på persondatasikkerheden",
        "ebiosRmStudy": "EBIOS RM-analyse",
        "documentContainer": "Dokument",
        "entityAssessment": "Enhedsvurdering",
        "evidence": "Bevis",
        "finding": "Fund",
        "findingsAssessment": "Opfølgning",
        "metricInstance": "Metrikinstans",
        "organisationObjective": "Mål",
        "postureAssessment": "Teknisk sikkerhedsniveau",
        "processing": "Behandling",
        "quantitativeRiskScenario": "CRQ-scenarie",
        "quantitativeRiskStudy": "CRQ-undersøgelse",
        "riskAssessment": "Risikovurdering",
        "rightRequest": "Anmodning om rettigheder",
        "solution": "Løsning",
    },
    "pl": {
        "asset": "Zasób",
        "businessImpactAnalysis": "Analiza wpływu biznesu",
        "contract": "Umowa",
        "dataBreach": "Naruszenie ochrony danych",
        "ebiosRmStudy": "Analiza EBIOS RM",
        "documentContainer": "Dokument",
        "entityAssessment": "Ocena podmiotu",
        "evidence": "Dowód",
        "finding": "Ustalenie",
        "findingsAssessment": "Zbiór ustaleń",
        "metricInstance": "Instancja metryki",
        "organisationObjective": "Cel",
        "postureAssessment": "Stan zabezpieczeń technicznych",
        "processing": "Czynność przetwarzania",
        "quantitativeRiskScenario": "Scenariusz CRQ",
        "quantitativeRiskStudy": "Analiza CRQ",
        "riskAssessment": "Ocena ryzyka",
        "rightRequest": "Żądanie realizacji prawa",
        "solution": "Rozwiązanie",
    },
    "ar": {
        "asset": "الأصل",
        "businessImpactAnalysis": "تحليل الأثر على الأعمال",
        "contract": "العقد",
        "dataBreach": "خرق بيانات",
        "ebiosRmStudy": "دراسة EBIOS RM",
        "documentContainer": "المستند",
        "entityAssessment": "تقييم الكيان",
        "evidence": "الدليل",
        "finding": "ملاحظة",
        "findingsAssessment": "سجل ملاحظات",
        "metricInstance": "نسخة المؤشر",
        "organisationObjective": "الهدف",
        "postureAssessment": "الوضع التقني",
        "processing": "المعالجة",
        "quantitativeRiskScenario": "سيناريو CRQ",
        "quantitativeRiskStudy": "دراسة CRQ",
        "riskAssessment": "تقييم المخاطر",
        "rightRequest": "طلب حق",
        "solution": "حل",
    },
    "el": {
        "asset": "Περιουσιακό στοιχείο",
        "businessImpactAnalysis": "Ανάλυση Επιχειρηματικού Αντίκτυπου",
        "contract": "Σύμβαση",
        "dataBreach": "Παραβίαση δεδομένων",
        "ebiosRmStudy": "Μελέτη Ebios RM",
        "documentContainer": "Έγγραφο",
        "entityAssessment": "Αξιολόγηση οντότητας",
        "evidence": "Αποδεικτικό",
        "finding": "Εύρημα",
        "findingsAssessment": "Παρακολούθηση",
        "metricInstance": "Στιγμιότυπο μετρικής",
        "organisationObjective": "Στόχος",
        "postureAssessment": "Τεχνική κατάσταση ασφάλειας",
        "processing": "Επεξεργασία",
        "quantitativeRiskScenario": "Σενάριο CRQ",
        "quantitativeRiskStudy": "Μελέτη CRQ",
        "riskAssessment": "Εκτίμηση κινδύνου",
        "rightRequest": "Αίτημα δικαιώματος",
        "solution": "Λύση",
    },
    "sk": {
        "asset": "Aktívum",
        "businessImpactAnalysis": "BIA analýza",
        "contract": "Zmluva",
        "dataBreach": "Porušenie ochrany osobných údajov",
        "ebiosRmStudy": "Štúdia Ebios RM",
        "documentContainer": "Dokument",
        "entityAssessment": "Hodnotenie subjektu",
        "evidence": "Dôkaz",
        "finding": "Zistenie",
        "findingsAssessment": "Sledovanie",
        "metricInstance": "Ukazovateľ",
        "organisationObjective": "Cieľ",
        "postureAssessment": "Stav technického zabezpečenia",
        "processing": "Spracovateľské činnosti",
        "quantitativeRiskScenario": "Scenár CRQ",
        "quantitativeRiskStudy": "Štúdia CRQ",
        "riskAssessment": "Hodnotenie rizika",
        "rightRequest": "Žiadosť o uplatnenie práv",
        "solution": "Riešenie",
    },
    "nb": {
        "asset": "Verdi",
        "businessImpactAnalysis": "Konsekvensanalyser",
        "contract": "Kontrakt",
        "dataBreach": "Personvernbrudd",
        "ebiosRmStudy": "EBIOS RM-analyse",
        "documentContainer": "Dokument",
        "entityAssessment": "Leverandørvurdering",
        "evidence": "Bevis",
        "finding": "Funn",
        "findingsAssessment": "Funnregister",
        "metricInstance": "Måleinstans",
        "organisationObjective": "Mål",
        "postureAssessment": "Sikkerhetstilstand",
        "processing": "Behandlingsaktivitet",
        "quantitativeRiskScenario": "CRQ-scenario",
        "quantitativeRiskStudy": "CRQ-analyse",
        "riskAssessment": "Risikovurdering",
        "rightRequest": "Rettighetsforespørsel",
        "solution": "Leverandørløsning",
    },
    "et": {
        "asset": "Vara",
        "businessImpactAnalysis": "Ärimõju analüüs",
        "contract": "Leping",
        "dataBreach": "Andmeleke",
        "ebiosRmStudy": "EBIOS RM uuring",
        "documentContainer": "Dokument",
        "entityAssessment": "Üksuse hinnang",
        "evidence": "Tõend",
        "finding": "Leid",
        "findingsAssessment": "Järeltegevus",
        "metricInstance": "Mõõdiku eksemplar",
        "organisationObjective": "Eesmärk",
        "postureAssessment": "Tehniline seisund",
        "processing": "Töötlus",
        "quantitativeRiskScenario": "CRQ stsenaarium",
        "quantitativeRiskStudy": "CRQ uuring",
        "riskAssessment": "Riskihindamine",
        "rightRequest": "Õigustaotlus",
        "solution": "Lahendus",
    },
}

_TASK_LIST_LABELS = {
    "de": {
        "due": "Fällig",
        "status": "Status",
        "not_set": "Nicht festgelegt",
        "unknown": "Unbekannt",
    },
    "en": {
        "due": "Due",
        "status": "Status",
        "not_set": "Not set",
        "unknown": "Unknown",
    },
    "fr": {
        "due": "Échéance",
        "status": "Statut",
        "not_set": "Non définie",
        "unknown": "Inconnue",
    },
    "hu": {
        "due": "Határidő",
        "status": "Állapot",
        "not_set": "Nincs megadva",
        "unknown": "Ismeretlen",
    },
    "nl": {
        "due": "Vervaldatum",
        "status": "Status",
        "not_set": "Niet ingesteld",
        "unknown": "Onbekend",
    },
    "pt": {
        "due": "Vencimento",
        "status": "Status",
        "not_set": "Não definido",
        "unknown": "Desconhecido",
    },
    "zh": {
        "due": "截止日期",
        "status": "状态",
        "not_set": "未设置",
        "unknown": "未知",
    },
    "id": {
        "due": "Batas waktu",
        "status": "Status",
        "not_set": "Tidak ditentukan",
        "unknown": "Tidak diketahui",
    },
    "es": {
        "due": "Vencimiento",
        "status": "Estado",
        "not_set": "No definido",
        "unknown": "Desconocido",
    },
    "it": {
        "due": "Scadenza",
        "status": "Stato",
        "not_set": "Non impostato",
        "unknown": "Sconosciuto",
    },
    "ro": {
        "due": "Scadență",
        "status": "Stare",
        "not_set": "Nedefinit",
        "unknown": "Necunoscut",
    },
    "tr": {
        "due": "Son Tarih",
        "status": "Durum",
        "not_set": "Belirtilmemiş",
        "unknown": "Bilinmeyen",
    },
    "ko": {
        "due": "마감일",
        "status": "상태",
        "not_set": "미설정",
        "unknown": "알 수 없음",
    },
    "lt": {
        "due": "Terminas",
        "status": "Būsena",
        "not_set": "Nenustatyta",
        "unknown": "Nežinoma",
    },
    "cs": {
        "due": "Termín odevzdání",
        "status": "Stav",
        "not_set": "Nenastaveno",
        "unknown": "Neznámý",
    },
    "uk": {
        "due": "Дата виконання",
        "status": "Статус",
        "not_set": "Не встановлено",
        "unknown": "Невідомо",
    },
    "hr": {
        "due": "Krajnji rok",
        "status": "Status",
        "not_set": "Nije postavljeno",
        "unknown": "Nepoznat",
    },
    "sl": {
        "due": "Rok",
        "status": "Status",
        "not_set": "Ni nastavljeno",
        "unknown": "Neznano",
    },
    "sv": {
        "due": "Förfallodatum",
        "status": "Status",
        "not_set": "Ej angivet",
        "unknown": "Okänt",
    },
    "da": {
        "due": "Forfaldsdato",
        "status": "Status",
        "not_set": "Ikke angivet",
        "unknown": "Ukendt",
    },
    "pl": {
        "due": "Termin",
        "status": "Status",
        "not_set": "Nie ustawiono",
        "unknown": "Nieznany",
    },
    "ar": {
        "due": "تاريخ الاستحقاق",
        "status": "الحالة",
        "not_set": "غير محدد",
        "unknown": "غير معروف",
    },
    "el": {
        "due": "Ημερομηνία λήξης",
        "status": "Κατάσταση",
        "not_set": "Δεν έχει οριστεί",
        "unknown": "Άγνωστο",
    },
    "sk": {
        "due": "Termín splnenia",
        "status": "Stav",
        "not_set": "Nenastavené",
        "unknown": "Neznámy",
    },
    "nb": {
        "due": "Frist",
        "status": "Status",
        "not_set": "Ikke angitt",
        "unknown": "Ukjent",
    },
    "et": {
        "due": "Tähtaeg",
        "status": "Olek",
        "not_set": "Määramata",
        "unknown": "Teadmata",
    },
}

_TASK_STATUSES = {
    "de": {
        "pending": "Ausstehend",
        "in_progress": "In Bearbeitung",
        "completed": "Abgeschlossen",
        "cancelled": "Abgebrochen",
    },
    "en": {
        "pending": "Pending",
        "in_progress": "In progress",
        "completed": "Completed",
        "cancelled": "Cancelled",
    },
    "fr": {
        "pending": "En attente",
        "in_progress": "En cours",
        "completed": "Terminé",
        "cancelled": "Annulé",
    },
    "hu": {
        "pending": "Függőben",
        "in_progress": "Folyamatban",
        "completed": "Teljesítve",
        "cancelled": "Lemondva",
    },
    "nl": {
        "pending": "In behandeling",
        "in_progress": "In uitvoering",
        "completed": "Voltooid",
        "cancelled": "Geannuleerd",
    },
    "pt": {
        "pending": "Pendente",
        "in_progress": "Em andamento",
        "completed": "Concluído",
        "cancelled": "Cancelado",
    },
    "zh": {
        "pending": "待处理",
        "in_progress": "进行中",
        "completed": "已完成",
        "cancelled": "已取消",
    },
    "id": {
        "pending": "Tertunda",
        "in_progress": "Sedang berjalan",
        "completed": "Selesai",
        "cancelled": "Dibatalkan",
    },
    "es": {
        "pending": "Pendiente",
        "in_progress": "En progreso",
        "completed": "Completado",
        "cancelled": "Cancelado",
    },
    "it": {
        "pending": "In attesa",
        "in_progress": "In corso",
        "completed": "Completato",
        "cancelled": "Cancellato",
    },
    "ro": {
        "pending": "În așteptare",
        "in_progress": "În desfășurare",
        "completed": "Finalizat",
        "cancelled": "Anulat",
    },
    "tr": {
        "pending": "Beklemede",
        "in_progress": "Devam Ediyor",
        "completed": "Tamamlandı",
        "cancelled": "İptal edildi",
    },
    "ko": {
        "pending": "대기 중",
        "in_progress": "진행 중",
        "completed": "완료됨",
        "cancelled": "취소됨",
    },
    "lt": {
        "pending": "Laukiama",
        "in_progress": "Vykdoma",
        "completed": "Užbaigta",
        "cancelled": "Atšaukta",
    },
    "cs": {
        "pending": "Nevyřízeno",
        "in_progress": "V řešení",
        "completed": "Dokončeno",
        "cancelled": "Zrušeno",
    },
    "uk": {
        "pending": "Очікує на розгляд",
        "in_progress": "У процесі",
        "completed": "Завершено",
        "cancelled": "Скасовано",
    },
    "hr": {
        "pending": "Na čekanju",
        "in_progress": "U tijeku",
        "completed": "Završen",
        "cancelled": "Otkazano",
    },
    "sl": {
        "pending": "Na čakanju",
        "in_progress": "V teku",
        "completed": "Dokončano",
        "cancelled": "Preklicano",
    },
    "sv": {
        "pending": "Väntande",
        "in_progress": "Pågår",
        "completed": "Slutförd",
        "cancelled": "Avbruten",
    },
    "da": {
        "pending": "Afventer",
        "in_progress": "I gang",
        "completed": "Fuldført",
        "cancelled": "Annulleret",
    },
    "pl": {
        "pending": "Oczekujące",
        "in_progress": "W toku",
        "completed": "Zakończone",
        "cancelled": "Anulowane",
    },
    "ar": {
        "pending": "قيد الانتظار",
        "in_progress": "قيد التقدم",
        "completed": "مكتمل",
        "cancelled": "ملغى",
    },
    "el": {
        "pending": "Σε εκκρεμότητα",
        "in_progress": "Σε εξέλιξη",
        "completed": "Ολοκληρωμένο",
        "cancelled": "Ακυρωμένο",
    },
    "sk": {
        "pending": "Čaká na spracovanie",
        "in_progress": "Rozpracované",
        "completed": "Dokončené",
        "cancelled": "Zrušené",
    },
    "nb": {
        "pending": "Venter",
        "in_progress": "Pågår",
        "completed": "Fullført",
        "cancelled": "Kansellert",
    },
    "et": {
        "pending": "Ootel",
        "in_progress": "Töös",
        "completed": "Lõpetatud",
        "cancelled": "Tühistatud",
    },
}


# Keys match the frontend catalogs (paraglide), so the inbox and the email agree.
_REGULATORY_LABELS = {
    "de": {
        "earlyWarning": "Frühwarnung (24 Std.)",
        "incidentNotification": "Vorfallmeldung (72 Std.)",
        "finalReport": "Abschlussbericht (1 Monat)",
        "gdprBreachNotification": "DSGVO-Meldung der Datenpanne (72 Std.)",
        "gapNoPurpose": "kein Zweck erfasst",
        "gapDpiaMissing": "DSFA erforderlich, aber nicht vorhanden",
        "gapRetentionMissing": "Aufbewahrungsfrist fehlt",
        "gapTransferMechanismMissing": "Übermittlung ohne Übermittlungsmechanismus",
    },
    "en": {
        "earlyWarning": "Early warning (24h)",
        "incidentNotification": "Incident notification (72h)",
        "finalReport": "Final report (1 month)",
        "gdprBreachNotification": "GDPR breach notification (72h)",
        "gapNoPurpose": "no purpose recorded",
        "gapDpiaMissing": "DPIA required but missing",
        "gapRetentionMissing": "retention period missing",
        "gapTransferMechanismMissing": "transfer without a transfer mechanism",
    },
    "fr": {
        "earlyWarning": "Alerte précoce (24 h)",
        "incidentNotification": "Notification d'incident (72 h)",
        "finalReport": "Rapport final (1 mois)",
        "gdprBreachNotification": "Notification de violation RGPD (72 h)",
        "gapNoPurpose": "aucune finalité renseignée",
        "gapDpiaMissing": "AIPD requise mais absente",
        "gapRetentionMissing": "durée de conservation manquante",
        "gapTransferMechanismMissing": "transfert sans mécanisme de transfert",
    },
    "hu": {
        "earlyWarning": "Korai előrejelzés (24 óra)",
        "incidentNotification": "Incidensbejelentés (72 óra)",
        "finalReport": "Zárójelentés (1 hónap)",
        "gdprBreachNotification": "Adatvédelmi incidens GDPR szerinti bejelentése (72 óra)",
        "gapNoPurpose": "nincs rögzített cél",
        "gapDpiaMissing": "hiányzik a szükséges adatvédelmi hatásvizsgálat",
        "gapRetentionMissing": "hiányzik a megőrzési idő",
        "gapTransferMechanismMissing": "adattovábbítás továbbítási mechanizmus nélkül",
    },
    "nl": {
        "earlyWarning": "Vroegtijdige waarschuwing (24 u)",
        "incidentNotification": "Incidentmelding (72 u)",
        "finalReport": "Eindverslag (1 maand)",
        "gdprBreachNotification": "AVG-melding van datalek (72 u)",
        "gapNoPurpose": "geen doeleinde geregistreerd",
        "gapDpiaMissing": "GEB vereist maar ontbreekt",
        "gapRetentionMissing": "bewaartermijn ontbreekt",
        "gapTransferMechanismMissing": "doorgifte zonder doorgiftemechanisme",
    },
    "pt": {
        "earlyWarning": "Alerta antecipado (24 h)",
        "incidentNotification": "Notificação de incidente (72 h)",
        "finalReport": "Relatório final (1 mês)",
        "gdprBreachNotification": "Notificação de violação LGPD/GDPR (72 h)",
        "gapNoPurpose": "nenhuma finalidade registrada",
        "gapDpiaMissing": "RIPD necessária, mas ausente",
        "gapRetentionMissing": "período de retenção ausente",
        "gapTransferMechanismMissing": "transferência sem mecanismo de transferência",
    },
    "zh": {
        "earlyWarning": "预警（24 小时）",
        "incidentNotification": "事件通知（72 小时）",
        "finalReport": "最终报告（1 个月）",
        "gdprBreachNotification": "GDPR 数据泄露通知（72 小时）",
        "gapNoPurpose": "未记录处理目的",
        "gapDpiaMissing": "需要 DPIA 但缺失",
        "gapRetentionMissing": "缺少保留期限",
        "gapTransferMechanismMissing": "数据传输无传输机制",
    },
    "id": {
        "earlyWarning": "Peringatan dini (24 jam)",
        "incidentNotification": "Notifikasi insiden (72 jam)",
        "finalReport": "Laporan akhir (1 bulan)",
        "gdprBreachNotification": "Notifikasi pelanggaran data GDPR (72 jam)",
        "gapNoPurpose": "tidak ada tujuan yang tercatat",
        "gapDpiaMissing": "DPIA diperlukan tetapi tidak ada",
        "gapRetentionMissing": "periode retensi tidak ada",
        "gapTransferMechanismMissing": "transfer tanpa mekanisme transfer",
    },
    "es": {
        "earlyWarning": "Alerta temprana (24 h)",
        "incidentNotification": "Notificación de incidente (72 h)",
        "finalReport": "Informe final (1 mes)",
        "gdprBreachNotification": "Notificación de violación del RGPD (72 h)",
        "gapNoPurpose": "sin finalidad registrada",
        "gapDpiaMissing": "EIPD requerida pero ausente",
        "gapRetentionMissing": "periodo de conservación ausente",
        "gapTransferMechanismMissing": "transferencia sin mecanismo de transferencia",
    },
    "it": {
        "earlyWarning": "Preallerta (24 ore)",
        "incidentNotification": "Notifica dell'incidente (72 ore)",
        "finalReport": "Relazione finale (1 mese)",
        "gdprBreachNotification": "Notifica di violazione dei dati personali ai sensi del GDPR (72 ore)",
        "gapNoPurpose": "nessuna finalità registrata",
        "gapDpiaMissing": "DPIA richiesta ma mancante",
        "gapRetentionMissing": "periodo di conservazione mancante",
        "gapTransferMechanismMissing": "trasferimento senza meccanismo di trasferimento",
    },
    "ro": {
        "earlyWarning": "Avertizare timpurie (24 h)",
        "incidentNotification": "Notificarea incidentului (72 h)",
        "finalReport": "Raport final (1 lună)",
        "gdprBreachNotification": "Notificarea încălcării securității datelor conform GDPR (72 h)",
        "gapNoPurpose": "niciun scop înregistrat",
        "gapDpiaMissing": "DPIA necesară, dar lipsește",
        "gapRetentionMissing": "perioadă de păstrare lipsă",
        "gapTransferMechanismMissing": "transfer fără mecanism de transfer",
    },
    "tr": {
        "earlyWarning": "Erken uyarı (24 saat)",
        "incidentNotification": "Olay bildirimi (72 saat)",
        "finalReport": "Nihai rapor (1 ay)",
        "gdprBreachNotification": "GDPR ihlal bildirimi (72 saat)",
        "gapNoPurpose": "kayıtlı amaç yok",
        "gapDpiaMissing": "DPIA gerekli ancak eksik",
        "gapRetentionMissing": "saklama süresi eksik",
        "gapTransferMechanismMissing": "aktarım mekanizması olmadan aktarım",
    },
    "ko": {
        "earlyWarning": "조기 경보 (24시간)",
        "incidentNotification": "사고 통지 (72시간)",
        "finalReport": "최종 보고서 (1개월)",
        "gdprBreachNotification": "GDPR 침해 통지 (72시간)",
        "gapNoPurpose": "등록된 목적 없음",
        "gapDpiaMissing": "DPIA 필요하나 누락됨",
        "gapRetentionMissing": "보존 기간 누락",
        "gapTransferMechanismMissing": "전송 메커니즘 없는 이전",
    },
    "lt": {
        "earlyWarning": "Ankstyvas įspėjimas (24 val.)",
        "incidentNotification": "Pranešimas apie incidentą (72 val.)",
        "finalReport": "Galutinė ataskaita (1 mėnuo)",
        "gdprBreachNotification": "Pranešimas apie BDAR pažeidimą (72 val.)",
        "gapNoPurpose": "neužregistruotas tikslas",
        "gapDpiaMissing": "PADPV reikalingas, bet jo nėra",
        "gapRetentionMissing": "trūksta saugojimo laikotarpio",
        "gapTransferMechanismMissing": "perdavimas be perdavimo mechanizmo",
    },
    "cs": {
        "earlyWarning": "Včasné varování (24 h)",
        "incidentNotification": "Oznámení incidentu (72 h)",
        "finalReport": "Závěrečná zpráva (1 měsíc)",
        "gdprBreachNotification": "Oznámení o porušení GDPR (72 h)",
        "gapNoPurpose": "žádný zaznamenaný účel",
        "gapDpiaMissing": "DPIA vyžadováno, ale chybí",
        "gapRetentionMissing": "chybí doba uchovávání",
        "gapTransferMechanismMissing": "přenos bez mechanismu přenosu",
    },
    "uk": {
        "earlyWarning": "Раннє попередження (24 год)",
        "incidentNotification": "Сповіщення про інцидент (72 год)",
        "finalReport": "Остаточний звіт (1 місяць)",
        "gdprBreachNotification": "Сповіщення про порушення GDPR (72 год)",
        "gapNoPurpose": "мета не зареєстрована",
        "gapDpiaMissing": "DPIA потрібна, але відсутня",
        "gapRetentionMissing": "відсутній строк зберігання",
        "gapTransferMechanismMissing": "передавання без механізму передавання",
    },
    "hr": {
        "earlyWarning": "Rano upozorenje (24 h)",
        "incidentNotification": "Obavijest o incidentu (72 h)",
        "finalReport": "Završno izvješće (1 mjesec)",
        "gdprBreachNotification": "Obavijest o povredi podataka prema GDPR-u (72 h)",
        "gapNoPurpose": "nije zabilježena svrha",
        "gapDpiaMissing": "DPIA je potrebna, ali nedostaje",
        "gapRetentionMissing": "nedostaje razdoblje čuvanja",
        "gapTransferMechanismMissing": "prijenos bez mehanizma prijenosa",
    },
    "sl": {
        "earlyWarning": "Zgodnje opozorilo (24 h)",
        "incidentNotification": "Obvestilo o incidentu (72 h)",
        "finalReport": "Končno poročilo (1 mesec)",
        "gdprBreachNotification": "Obvestilo o kršitvi varstva podatkov po GDPR (72 h)",
        "gapNoPurpose": "namen ni zabeležen",
        "gapDpiaMissing": "DPIA je potrebna, a manjka",
        "gapRetentionMissing": "manjka obdobje hrambe",
        "gapTransferMechanismMissing": "prenos brez mehanizma za prenos",
    },
    "sv": {
        "earlyWarning": "Tidig varning (24 h)",
        "incidentNotification": "Incidentanmälan (72 h)",
        "finalReport": "Slutrapport (1 månad)",
        "gdprBreachNotification": "Anmälan om personuppgiftsincident enligt GDPR (72 h)",
        "gapNoPurpose": "inget ändamål registrerat",
        "gapDpiaMissing": "DPIA krävs men saknas",
        "gapRetentionMissing": "lagringsperiod saknas",
        "gapTransferMechanismMissing": "överföring utan överföringsmekanism",
    },
    "da": {
        "earlyWarning": "Tidlig varsling (24 t)",
        "incidentNotification": "Anmeldelse af hændelse (72 t)",
        "finalReport": "Endelig rapport (1 måned)",
        "gdprBreachNotification": "Anmeldelse af brud på persondatasikkerheden iht. GDPR (72 t)",
        "gapNoPurpose": "intet formål registreret",
        "gapDpiaMissing": "DPIA kræves, men mangler",
        "gapRetentionMissing": "opbevaringsperiode mangler",
        "gapTransferMechanismMissing": "overførsel uden overførselsmekanisme",
    },
    "pl": {
        "earlyWarning": "Wczesne ostrzeżenie (24 h)",
        "incidentNotification": "Zgłoszenie incydentu (72 h)",
        "finalReport": "Raport końcowy (1 miesiąc)",
        "gdprBreachNotification": "Zgłoszenie naruszenia ochrony danych zgodnie z RODO (72 h)",
        "gapNoPurpose": "brak zarejestrowanego celu",
        "gapDpiaMissing": "brak wymaganej oceny DPIA",
        "gapRetentionMissing": "brak okresu przechowywania",
        "gapTransferMechanismMissing": "przekazanie bez mechanizmu przekazywania",
    },
    "ar": {
        "earlyWarning": "إنذار مبكر (24 ساعة)",
        "incidentNotification": "الإبلاغ عن حادث (72 ساعة)",
        "finalReport": "التقرير النهائي (شهر واحد)",
        "gdprBreachNotification": "الإبلاغ عن خرق البيانات وفقًا لـ GDPR (72 ساعة)",
        "gapNoPurpose": "لا يوجد غرض مسجل",
        "gapDpiaMissing": "تقييم الأثر (DPIA) مطلوب ولكنه مفقود",
        "gapRetentionMissing": "مدة الاحتفاظ مفقودة",
        "gapTransferMechanismMissing": "نقل دون آلية نقل",
    },
    "el": {
        "earlyWarning": "Έγκαιρη προειδοποίηση (24 ώρες)",
        "incidentNotification": "Κοινοποίηση περιστατικού (72 ώρες)",
        "finalReport": "Τελική έκθεση (1 μήνας)",
        "gdprBreachNotification": "Κοινοποίηση παραβίασης δεδομένων σύμφωνα με τον GDPR (72 ώρες)",
        "gapNoPurpose": "δεν έχει καταχωριστεί σκοπός",
        "gapDpiaMissing": "λείπει η απαιτούμενη εκτίμηση αντικτύπου (DPIA)",
        "gapRetentionMissing": "λείπει η περίοδος διατήρησης",
        "gapTransferMechanismMissing": "διαβίβαση χωρίς μηχανισμό διαβίβασης",
    },
    "sk": {
        "earlyWarning": "Včasné varovanie (24 h)",
        "incidentNotification": "Oznámenie incidentu (72 h)",
        "finalReport": "Záverečná správa (1 mesiac)",
        "gdprBreachNotification": "Oznámenie porušenia ochrany osobných údajov podľa GDPR (72 h)",
        "gapNoPurpose": "chýba zaregistrovaný účel",
        "gapDpiaMissing": "chýba vyžadované posúdenie vplyvu (DPIA)",
        "gapRetentionMissing": "chýba doba uchovávania",
        "gapTransferMechanismMissing": "prenos bez mechanizmu prenosu",
    },
    "nb": {
        "earlyWarning": "Tidlig varsel (24 t)",
        "incidentNotification": "Varsling om hendelse (72 t)",
        "finalReport": "Sluttrapport (1 måned)",
        "gdprBreachNotification": "Melding om personvernbrudd i henhold til GDPR (72 t)",
        "gapNoPurpose": "mangler registrert formål",
        "gapDpiaMissing": "mangler påkrevd personvernkonsekvensvurdering (DPIA)",
        "gapRetentionMissing": "mangler lagringstid",
        "gapTransferMechanismMissing": "overføring uten overføringsmekanisme",
    },
    "et": {
        "earlyWarning": "Varajane hoiatus (24 h)",
        "incidentNotification": "Intsidendist teavitamine (72 h)",
        "finalReport": "Lõpparuanne (1 kuu)",
        "gdprBreachNotification": "Isikuandmetega seotud rikkumise teavitus vastavalt GDPR-ile (72 h)",
        "gapNoPurpose": "registreeritud eesmärk puudub",
        "gapDpiaMissing": "nõutav andmekaitsealane mõjuhinnang (DPIA) puudub",
        "gapRetentionMissing": "säilitustähtaeg puudub",
        "gapTransferMechanismMissing": "edastamine ilma edastamismehhanismita",
    },
}


def localize_regulatory_label(key: str, locale: Optional[str]) -> str:
    """A regulatory deadline or GDPR record gap, phrased for the recipient."""
    return _REGULATORY_LABELS[_language_code(locale)].get(key, key)


def _language_code(locale: Optional[str]) -> str:
    """Normalize a locale such as ``de-DE`` to a supported language code.

    "Supported" means it keys ``_DAY_UNITS``, whose keys mirror the template
    directories; anything else resolves to ``"en"``.
    """
    language = (locale or "en").split("-")[0].lower()
    return language if language in _DAY_UNITS else "en"


# Language codes whose Django date formats live under a different locale name.
_DJANGO_DATE_LOCALE = {"zh": "zh-hans"}

# Served by Django's "E" date specifier (genitive month) instead of "F".
_GENITIVE_MONTH_LANGUAGES = frozenset({"cs", "pl", "uk", "hr", "lt", "el"})


def localize_day_unit(days: int, locale: Optional[str]) -> str:
    """Return the language-specific day unit for a numeric duration."""
    singular, plural = _DAY_UNITS[_language_code(locale)]
    return singular if days == 1 else plural


def localize_assignment_decision(decision: str, locale: Optional[str]) -> str:
    """Return an assignment decision phrased for the recipient's language."""
    language = _language_code(locale)
    return _ASSIGNMENT_DECISIONS[language].get(
        decision, decision.replace("_", " ").lower()
    )


def localize_state(state: str, locale: Optional[str]) -> str:
    """A state as the UI labels it (paraglide key == state value)."""
    return _STATE_LABELS[_language_code(locale)].get(state, state)


def paraglide_model_key(model) -> str:
    """The catalog key naming *model* in the UI, matched case-insensitively against
    the model name (EbiosRMStudy -> ebiosRmStudy)."""
    name = model._meta.model_name
    return next((k for k in _MODEL_LABELS["en"] if k.lower() == name), name)


MODEL_NAME_TO_FRONTEND_ROUTE: dict[str, str] = {
    "asset": "assets",
    "businessimpactanalysis": "business-impact-analysis",
    "contract": "contracts",
    "databreach": "data-breaches",
    "documentcontainer": "document-containers",
    "ebiosrmstudy": "ebios-rm",
    "entityassessment": "entity-assessments",
    "evidence": "evidences",
    "finding": "findings",
    "findingsassessment": "findings-assessments",
    "metricinstance": "metric-instances",
    "organisationobjective": "organisation-objectives",
    "postureassessment": "posture-assessments",
    "processing": "processings",
    "quantitativeriskscenario": "quantitative-risk-scenarios",
    "quantitativeriskstudy": "quantitative-risk-studies",
    "riskassessment": "risk-assessments",
    "rightrequest": "right-requests",
    "securityexception": "security-exceptions",
    "solution": "solutions",
}
"""Maps a django `model_name` to a frontend (SvelteKit) route."""


def object_url(obj) -> str:
    """Deep link to *obj*'s detail page, or the app root if its route is unknown."""
    base = settings.CISO_ASSISTANT_URL
    route = MODEL_NAME_TO_FRONTEND_ROUTE.get(obj._meta.model_name)
    return f"{base}/{route}/{obj.pk}" if route else base


def localize_model_name(key: str, locale: Optional[str]) -> str:
    return _MODEL_LABELS[_language_code(locale)].get(key, key)


def get_email_preferences(email: str) -> tuple[str, str]:
    """
    Resolve the recipient's language and date format preferences.

    User preferences take precedence over the instance defaults. External email
    recipients, who have no user record, receive the instance defaults.
    """
    try:
        user = User.objects.filter(email__iexact=email).first()
        if user:
            preferences = user.get_preferences()
            return (
                preferences.get("lang", "en"),
                preferences.get("date_format", "auto"),
            )
    except Exception as e:
        logger.warning("Failed to resolve user preferences for email lookup: %s", e)

    try:
        return default_language(), default_date_format()
    except Exception as e:
        logger.warning("Failed to resolve defaults from global settings: %s", e)

    return "en", "auto"


def get_locale_for_email(email: str) -> str:
    """Resolve the preferred locale for a given email address."""
    locale, _ = get_email_preferences(email)
    return locale


def localize_not_set(locale: str | None) -> str:
    """Return the recipient language's wording for a missing value."""
    return _TASK_LIST_LABELS[_language_code(locale)]["not_set"]


def format_email_date_or_not_set(
    value, locale: str | None, preference: str = "auto"
) -> str:
    """Format a date for an email, or its language's wording when there is none."""
    if value is None:
        return localize_not_set(locale)
    return format_email_date(value, locale, preference)


def format_email_date(value, locale: Optional[str], preference: str = "auto") -> str:
    """Format a date for an email using the recipient's UI preference."""
    if preference not in User.DATE_FORMATS:
        preference = "auto"

    if preference == "iso":
        return value.strftime("%Y-%m-%d")
    if preference == "ddmmyyyy":
        return value.strftime("%d/%m/%Y")
    if preference == "mmddyyyy":
        return value.strftime("%m/%d/%Y")

    # Localize under the recipient's language so a date never renders in English.
    # Django ships its date formats under "zh-hans", not the bare "zh" paraglide
    # uses, so without the mapping zh would fall back to US-style dates.
    language = _language_code(locale)
    with override(_DJANGO_DATE_LOCALE.get(language, language)):
        if preference == "long_dmy":
            # "E" elsewhere would wrongly capitalize the month (e.g. fr, nb).
            month = "E" if language in _GENITIVE_MONTH_LANGUAGES else "F"
            return django_date_format(value, f"j {month} Y")
        if preference == "long_mdy":
            return django_date_format(value, "F j, Y")
        return django_date_format(value, "SHORT_DATE_FORMAT")


def get_disabled_email_templates() -> set:
    """
    Return the set of template keys disabled by the administrator.
    Stored in GlobalSettings(name="general").value["disabled_email_templates"].
    An absent or malformed entry means every template is enabled.
    """
    try:
        general = GlobalSettings.objects.filter(name="general").first()
        if general and isinstance(general.value, dict):
            disabled = general.value.get("disabled_email_templates", [])
            if isinstance(disabled, list):
                return {key for key in disabled if isinstance(key, str)}
    except Exception as e:
        logger.warning("Failed to resolve disabled email templates: %s", e)
    return set()


def is_email_template_enabled(template_name: str) -> bool:
    """Whether emails using this template may be sent (enabled by default)."""
    return template_name not in get_disabled_email_templates()


def _load_custom_email_template(
    template_name: str, locale: str
) -> Optional[Dict[str, str]]:
    """
    Try to load a custom email template override from the database.
    Returns None if no active override exists.
    """
    try:
        from core.models import CustomEmailTemplate

        override = CustomEmailTemplate.objects.filter(
            template_key=template_name,
            language=locale,
            is_active=True,
        ).first()
        if override:
            return {"subject": override.subject, "body": override.body}
    except Exception as e:
        logger.warning(
            "Failed to load custom email template override",
            template=template_name,
            locale=locale,
            exc_info=e,
        )
    return None


def load_email_template(
    template_name: str,
    locale: Optional[str] = None,
    builtin_only: bool = False,
) -> Optional[Dict[str, str]]:
    """
    Load email template, checking for custom overrides first, then falling
    back to the built-in YAML file.

    Args:
        template_name: Name of the template (e.g., 'expired_controls')
        locale: Language code (e.g., 'en', 'fr'). If None, uses current Django language
        builtin_only: If True, skip custom overrides and load only the built-in YAML file

    Returns:
        Dictionary with 'subject' and 'body' keys, or None if not found
    """
    if locale is None:
        locale = get_language() or "en"
    # Normalize locale: 'fr-FR' -> 'fr', '' -> 'en'
    locale = locale.split("-")[0].lower() or "en"

    # Check for custom override first
    if not builtin_only:
        custom = _load_custom_email_template(template_name, locale)
        if custom:
            return custom

    # Construct file path
    template_file = TEMPLATE_BASE_PATH / locale / f"{template_name}.yaml"

    # If locale-specific template doesn't exist, fall back to English
    if not template_file.exists():
        if locale != "en":
            logger.warning(
                f"Template {template_file} not found, falling back to English"
            )
            template_file = TEMPLATE_BASE_PATH / "en" / f"{template_name}.yaml"

        if not template_file.exists():
            logger.error(f"Template {template_file} not found")
            return None

    try:
        with open(template_file, "r", encoding="utf-8") as f:
            template_data = yaml_safe_load(f)

        # Validate template structure
        if (
            not isinstance(template_data, dict)
            or "subject" not in template_data
            or "body" not in template_data
        ):
            logger.error(f"Invalid template structure in {template_file}")
            return None

        return template_data
    except Exception as e:
        logger.error(f"Error loading template {template_file}: {str(e)}")
        return None


def markdown_to_html(text: str) -> str:
    """
    Convert Markdown text to HTML for email bodies.

    Context variables should already be HTML-escaped before substitution
    into the template. The template body itself is authored by admins
    (who have change_globalsettings permission), so raw HTML in the
    template is an accepted trust boundary.

    All <a> links get target="_blank" so they open in a new tab
    (important for webmail clients, email previews, and embedded iframes).
    """
    html = markdown.markdown(
        text,
        extensions=["nl2br", "sane_lists"],
    )
    # Add target="_blank" with rel="noopener noreferrer" to all <a> tags
    # - noopener: prevents the opened page from accessing window.opener
    # - noreferrer: prevents sending the Referer header to the linked page
    html = re.sub(
        r"<a(?![^>]*\btarget=)",
        '<a target="_blank" rel="noopener noreferrer"',
        html,
    )
    return html


_RTL_LANGUAGES = frozenset({"ar", "he", "fa", "ur"})


def _is_rtl_language(language: str) -> bool:
    """Whether the given supported-language code is written right-to-left."""
    return language in _RTL_LANGUAGES


def render_email_template(
    template_name: str,
    context: Dict,
    locale: Optional[str] = None,
    recipient_email: Optional[str] = None,
) -> Optional[Dict[str, str]]:
    """
    Render email template with context variables.

    Template bodies support Markdown syntax. The returned dict contains:
    - 'subject': plain text subject line
    - 'body': plain text body (for email clients that don't support HTML)
    - 'html_body': HTML body converted from Markdown

    Args:
        template_name: Name of the template (e.g., 'expired_controls')
        context: Dictionary of variables to substitute in template
        locale: Language code. If None, resolves from recipient_email or uses current Django language
        recipient_email: Email address of recipient, used to resolve locale from user preferences

    Returns:
        Dictionary with 'subject', 'body', and 'html_body' keys.
        Returns None if the template is disabled in settings (intentional skip),
        or an empty dict if the template could not be loaded or rendered (failure).
    """
    if not is_email_template_enabled(template_name):
        logger.info(
            "Email template is disabled in settings, skipping send",
            template=template_name,
        )
        return None

    if locale is None and recipient_email:
        locale = get_locale_for_email(recipient_email)
    template_data = load_email_template(template_name, locale)
    if not template_data:
        logger.error(f"Failed to load template {template_name}")
        return {}

    try:
        # Add default context variables
        full_context = get_default_context()
        full_context.update(context)

        # Escape context values for safe HTML embedding.
        # MarkdownSafe values are already formatted Markdown (e.g. links)
        # and must NOT be escaped, so the Markdown->HTML pass can convert them.
        html_context = {
            k: (
                str(v)
                if isinstance(v, MarkdownSafe)
                else _escape_markdown_inline(str(v))
                if isinstance(v, MarkdownPlainText)
                else html_escape(str(v))
            )
            for k, v in full_context.items()
        }

        # Use string.Template for safe substitution
        subject = Template(template_data["subject"]).safe_substitute(full_context)
        body = Template(template_data["body"]).safe_substitute(full_context)
        html_body_raw = Template(template_data["body"]).safe_substitute(html_context)
        html_body = markdown_to_html(html_body_raw)
        # An RTL locale with no template (e.g. ur) renders in English, so key the
        # direction off the resolved language rather than the requested locale.
        if _is_rtl_language(_language_code(locale)):
            html_body = f'<div dir="rtl">{html_body}</div>'

        return {"subject": subject, "body": body, "html_body": html_body}
    except Exception as e:
        logger.error(f"Error rendering template {template_name}: {str(e)}")
        return {}


def format_control_list(
    controls, *, locale: Optional[str] = "en", date_format: str = "auto"
) -> str:
    """
    Format a list of controls for email templates

    Args:
        controls: List of AppliedControl objects
        locale: Recipient language used for dates
        date_format: Recipient date format preference

    Returns:
        Formatted string with control information
    """
    control_lines = []
    for control in controls:
        if hasattr(control, "eta") and control.eta:
            eta = format_email_date(control.eta, locale, date_format)
            control_lines.append(f"- {control.name} (ETA: {eta})")
        else:
            control_lines.append(f"- {control.name}")

    return "\n".join(control_lines)


def format_assessment_list(
    assessments, *, locale: str | None = "en", date_format: str = "auto"
) -> str:
    """
    Format a list of assessments for email templates

    Args:
        assessments: List of ComplianceAssessment objects
        locale: Recipient language used for dates
        date_format: Recipient date format preference

    Returns:
        Formatted string with assessment information
    """
    assessment_lines = []
    for assessment in assessments:
        framework_name = (
            assessment.framework.name if assessment.framework else "No framework"
        )
        due_date = format_email_date_or_not_set(
            assessment.due_date, locale, date_format
        )
        assessment_lines.append(
            f"- {assessment.name} (Framework: {framework_name}, Due: {due_date})"
        )

    return "\n".join(assessment_lines)


def format_evidence_list(
    evidences, *, locale: str | None = "en", date_format: str = "auto"
) -> str:
    """
    Format a list of evidences for email templates

    Args:
        evidences: List of Evidence objects
        locale: Recipient language used for dates
        date_format: Recipient date format preference

    Returns:
        Formatted string with evidence information
    """
    evidence_lines = []
    for evidence in evidences:
        expiry_date = format_email_date_or_not_set(
            evidence.expiry_date, locale, date_format
        )
        status = (
            evidence.get_status_display()
            if hasattr(evidence, "get_status_display")
            else evidence.status
        )
        evidence_lines.append(
            f"- {evidence.name} (Status: {status}, Expiry: {expiry_date})"
        )

    return "\n".join(evidence_lines)


def format_security_exception_list(
    security_exceptions, *, locale: str | None = "en", date_format: str = "auto"
) -> str:
    """
    Format a list of security exceptions for email templates

    Args:
        security_exceptions: List of SecurityException objects
        locale: Recipient language used for dates
        date_format: Recipient date format preference

    Returns:
        Formatted string with security exception information
    """
    exception_lines = []
    for exception in security_exceptions:
        expiration_date = format_email_date_or_not_set(
            exception.expiration_date, locale, date_format
        )
        status = (
            exception.get_status_display()
            if hasattr(exception, "get_status_display")
            else exception.status
        )
        ref_id = f"{exception.ref_id} - " if exception.ref_id else ""
        exception_lines.append(
            f"- {ref_id}{exception.name} (Status: {status}, Expiration: {expiration_date})"
        )

    return "\n".join(exception_lines)


def format_validation_list(
    validations, *, locale: str | None = "en", date_format: str = "auto"
) -> str:
    """
    Format a list of validation flows for email templates

    Args:
        validations: List of ValidationFlow objects
        locale: Recipient language used for dates
        date_format: Recipient date format preference

    Returns:
        Formatted string with validation flow information
    """
    validation_lines = []
    for validation in validations:
        deadline = format_email_date_or_not_set(
            validation.validation_deadline, locale, date_format
        )
        requester_name = (
            f"{validation.requester.first_name} {validation.requester.last_name}".strip()
            if validation.requester
            and (validation.requester.first_name or validation.requester.last_name)
            else validation.requester.email
            if validation.requester
            else "Unknown"
        )
        validation_lines.append(
            f"- {validation.ref_id} (Requester: {requester_name}, Deadline: {deadline})"
        )

    return "\n".join(validation_lines)


def format_task_node_list(
    task_nodes,
    include_description: bool = False,
    *,
    locale: Optional[str] = "en",
    date_format: str = "auto",
) -> MarkdownSafe:
    """
    Format a list of task nodes for email templates.

    Each task node is rendered as a Markdown link pointing to its detail page,
    so recipients can click through directly.

    Args:
        task_nodes: List of TaskNode objects
        include_description: If True, include the task template description
            below each task entry
        locale: Recipient language used for labels and status values
        date_format: Recipient date format preference

    Returns:
        MarkdownSafe string with task node information (contains Markdown links)
    """
    base_url = getattr(settings, "CISO_ASSISTANT_URL", "http://localhost:5173")
    language = _language_code(locale)
    labels = _TASK_LIST_LABELS[language]
    items = []
    for node in task_nodes:
        name = (
            html_escape(node.task_template.name)
            if node.task_template
            else labels["unknown"]
        )
        due_date = (
            format_email_date(node.due_date, locale, date_format)
            if node.due_date
            else labels["not_set"]
        )
        status = _TASK_STATUSES[language].get(
            node.status, node.status.replace("_", " ")
        )
        # Recurrent tasks link to the task node (each occurrence is distinct),
        # non-recurrent tasks link to the task template (the main object).
        if node.task_template and node.task_template.is_recurrent:
            node_url = f"{base_url}/task-nodes/{node.id}"
        else:
            template_id = node.task_template.id if node.task_template else node.id
            node_url = f"{base_url}/task-templates/{template_id}"
        link = (
            f'<a target="_blank" rel="noopener noreferrer" href="{node_url}">{name}</a>'
        )
        item = (
            f"<li>{link}<br>{labels['due']}: {html_escape(due_date)}"
            f"<br>{labels['status']}: {html_escape(status)}"
        )
        if (
            include_description
            and node.task_template
            and node.task_template.description
        ):
            # Escape HTML first to prevent injection, then convert Markdown.
            desc_escaped = html_escape(node.task_template.description.strip())
            desc_html = markdown_to_html(desc_escaped)
            item += f"<br>{desc_html}"
        item += "</li>"
        items.append(item)

    return MarkdownSafe("<ul>" + "".join(items) + "</ul>")


def get_default_context() -> Dict[str, str]:
    """
    Get default context variables for email templates

    Returns:
        Dictionary with default context variables
    """
    return {
        "ciso_assistant_url": getattr(
            settings, "CISO_ASSISTANT_URL", "http://localhost:5173"
        ),
    }


def send_templated_notification(
    template_name: str,
    context: Dict,
    recipient_email: str,
    locale: Optional[str] = None,
) -> bool:
    """
    Helper function to send a notification using a template

    Args:
        template_name: Name of the email template
        context: Context variables for the template
        recipient_email: Email address to send to
        locale: Language code for the template

    Returns:
        True if email was queued successfully, False otherwise
    """
    from .tasks import check_email_configuration, send_notification_email

    if not check_email_configuration(recipient_email):
        return False

    rendered = render_email_template(
        template_name, context, locale=locale, recipient_email=recipient_email
    )
    if not rendered:
        return False

    send_notification_email(
        rendered["subject"],
        rendered["body"],
        recipient_email,
        rendered.get("html_body"),
    )
    return True
