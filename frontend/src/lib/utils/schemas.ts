// schema for the validation of forms
import { z } from 'zod';

// Zod v4 removed AnyZodObject — split into two purpose-specific types:
// FormDataShape: for SuperValidated<T> consumers (form data records)
// ZodSchema: for actual Zod schema instances (SCHEMA_MAP, typed schema exports)
export type FormDataShape = Record<string, unknown>;
// eslint-disable-next-line @typescript-eslint/no-explicit-any
export type ZodSchema = z.ZodObject<any>;
import * as m from '#paraglide/messages.js';

const toArrayPreprocessor = (value: unknown) => {
	if (Array.isArray(value)) {
		return value;
	}

	switch (typeof value) {
		case 'string':
		case 'number':
		case 'bigint':
		case 'boolean':
			return [value];

		default:
			return value; // could not coerce, return the original and face the consequences during validation
	}
};

const CURRENCY_SYMBOLS = [
	'€',
	'$',
	'£',
	'¥',
	'C$',
	'A$',
	'NZ$',
	'CHF',
	'CN¥',
	'₹',
	'₩',
	'S$',
	'HK$',
	'SEK',
	'NOK',
	'DKK',
	'R$',
	'MX$',
	'ZAR',
	'₺',
	'PLN',
	'NT$',
	'฿',
	'MYR',
	'₴',
	'XPF'
] as const;

// JSON schema
const literalSchema = z.union([z.string(), z.number(), z.boolean(), z.null()]);
type Literal = z.infer<typeof literalSchema>;
type Json = Literal | { [key: string]: Json } | Json[];
const jsonSchema: z.ZodType<Json> = z.lazy(() =>
	z.union([literalSchema, z.array(jsonSchema), z.record(z.string(), jsonSchema)])
);

export const quickStartSchema = z.object({
	folder: z.string().uuid().optional(),
	audit_name: z.string().nonempty(),
	framework: z.string().url(),
	create_risk_assessment: z.boolean().default(true),
	risk_matrix: z.string().url().optional(),
	risk_assessment_name: z.string().optional()
});

export const loginSchema = z
	.object({
		username: z
			.string({
				error: 'Email is required'
			})
			.email(),
		password: z.string({
			error: 'Password is required'
		})
	})
	.required();

export const reauthenticateSchema = z
	.object({
		mode: z.enum(['password', 'webauthn', 'totp', 'recovery_codes']).optional(),
		password: z.string().optional(),
		code: z
			.string()
			.regex(/^(\d{6,8})?$/, { error: 'incorrectCode' })
			.optional(),
		credential: z.string().optional()
	})
	// An empty code is fine in the other modes (a leftover from switching), not in a code mode.
	.refine((data) => !(data.mode === 'totp' || data.mode === 'recovery_codes') || !!data.code, {
		error: 'incorrectCode',
		path: ['code']
	});

export const emailSchema = z
	.object({
		email: z.string({
			error: 'Email is required'
		})
	})
	.required();

// Utility functions for commonly used schema structures
const nameSchema = z
	.string({
		error: 'Name is required'
	})
	.min(1)
	.max(200);

const descriptionSchema = z.string().optional().nullable();

const NameDescriptionMixin = {
	name: nameSchema,
	description: descriptionSchema
};

export const FolderSchema = z.object({
	...NameDescriptionMixin,
	ref_id: z.string().max(100).optional(),
	parent_folder: z.string(),
	create_iam_groups: z.boolean().default(false),
	filtering_labels: z.array(z.string()).optional(),
	default_role: z.string().uuid().optional().nullable()
});

export const FolderImportSchema = z.object({
	name: nameSchema,
	file: z.instanceof(File),
	load_missing_libraries: z.coerce.boolean().default(false),
	create_missing_asset_classes: z.coerce.boolean().default(false)
	//NOTE: coerce is used to handle checkbox form values which can be strings ('true'/'false')
	//or booleans (true/false). Without coerce, form validation fails inconsistently.
});

export const PerimeterSchema = z.object({
	...NameDescriptionMixin,
	folder: z.string(),
	ref_id: z.string().optional(),
	lc_status: z.string().optional().default('in_design'),
	default_assignee: z.array(z.string().optional()).optional(),
	reference_link: z
		.string()
		.refine((val) => val === '' || (val.startsWith('http') && URL.canParse(val)), {
			message: "Link must be either empty or a valid URL starting with 'http'"
		})
		.optional()
});

export const RiskMatrixSchema = z.object({
	...NameDescriptionMixin,
	folder: z.string(),
	json_definition: z.string(),
	is_enabled: z.boolean()
});

export const LibraryUploadSchema = z.object({
	file: z.instanceof(File).optional()
});

export const WorkflowImportSchema = z.object({
	file: z.instanceof(File),
	folder: z.string().uuid().optional(),
	// JSON object of {secretName: value} typed in the import dialog.
	secrets: z.string().optional()
});

export const RiskAssessmentSchema = z.object({
	filtering_labels: z.string().optional().array().optional(),
	...NameDescriptionMixin,
	genericcollection: z.preprocess(toArrayPreprocessor, z.array(z.string().optional())).optional(),
	version: z.string().optional().default('1.0'),
	folder: z.string(),
	perimeter: z.string().optional().nullable(),
	status: z.string().optional().nullable(),
	ref_id: z.string().optional(),
	risk_matrix: z.string(),
	risk_tolerance: z.number().optional().default(-1),
	eta: z.union([z.literal('').transform(() => null), z.iso.date()]).nullish(),
	due_date: z.union([z.literal('').transform(() => null), z.iso.date()]).nullish(),
	authors: z.array(z.string().optional()).optional(),
	reviewers: z.array(z.string().optional()).optional(),
	observation: z.string().optional().nullable(),
	ebios_rm_study: z.string().uuid().optional(),
	is_locked: z.boolean().optional().default(false),
	auto_sync: z.boolean().optional().default(false)
});

export const ThreatSchema = z.object({
	...NameDescriptionMixin,
	folder: z.string(),
	provider: z.string().optional().nullable(),
	ref_id: z.string().optional(),
	annotation: z.string().optional().nullable(),
	filtering_labels: z.string().optional().array().optional(),
	findings: z.string().uuid().optional().array().optional()
});

export const TTPCatalogSchema = z.object({
	...NameDescriptionMixin,
	folder: z.string(),
	provider: z.string().optional().nullable(),
	ref_id: z.string().optional(),
	annotation: z.string().optional().nullable()
});

export const TacticSchema = z.object({
	...NameDescriptionMixin,
	folder: z.string(),
	provider: z.string().optional().nullable(),
	ref_id: z.string().optional(),
	annotation: z.string().optional().nullable(),
	catalog: z.string().uuid(),
	order_id: z.number().optional().nullable()
});

export const ThreatModelSchema = z.object({
	filtering_labels: z.string().optional().array().optional(),
	...NameDescriptionMixin,
	folder: z.string(),
	ref_id: z.string().optional(),
	catalog: z.string().uuid({ message: 'Select a TTP catalog' })
});

export const TechniqueSchema = z.object({
	...NameDescriptionMixin,
	folder: z.string(),
	provider: z.string().optional().nullable(),
	ref_id: z.string().optional(),
	annotation: z.string().optional().nullable(),
	filtering_labels: z.string().optional().array().optional(),
	catalog: z.string().uuid().optional().nullable(),
	parent: z.string().uuid().optional().nullable(),
	tactics: z.string().uuid().optional().array().optional(),
	reference_controls: z.string().uuid().optional().array().optional(),
	is_deprecated: z.boolean().optional()
});

export const SecurityAdvisorySchema = z.object({
	...NameDescriptionMixin,
	folder: z.string(),
	provider: z.string().optional().nullable(),
	ref_id: z.string().optional(),
	annotation: z.string().optional().nullable(),
	source: z.string().optional(),
	aliases: z.any().optional().nullable(),
	library: z.string().uuid().optional().nullable(),
	filtering_labels: z.string().optional().array().optional(),
	published_date: z.union([z.literal('').transform(() => null), z.iso.date()]).nullish(),
	cvss_base_score: z.coerce.number().min(0).max(10).optional().nullable(),
	cvss_vector: z.string().optional().nullable(),
	epss_score: z.coerce.number().min(0).max(1).optional().nullable(),
	epss_percentile: z.coerce.number().min(0).max(1).optional().nullable(),
	is_actively_exploited: z.boolean().default(false).optional(),
	exploited_date_added: z.union([z.literal('').transform(() => null), z.iso.date()]).nullish()
});

export const CWESchema = z.object({
	...NameDescriptionMixin,
	folder: z.string(),
	provider: z.string().optional().nullable(),
	ref_id: z.string().optional(),
	annotation: z.string().optional().nullable(),
	library: z.string().uuid().optional().nullable(),
	filtering_labels: z.string().optional().array().optional()
});

export const RiskScenarioSchema = z.object({
	...NameDescriptionMixin,
	applied_controls: z.string().uuid().optional().array().optional(),
	existing_applied_controls: z.string().uuid().optional().array().optional(),
	inherent_proba: z.number().optional(),
	inherent_impact: z.number().optional(),
	current_proba: z.number().optional(),
	current_impact: z.number().optional(),
	residual_proba: z.number().optional(),
	residual_impact: z.number().optional(),
	target_treatment_date: z.union([z.literal('').transform(() => null), z.iso.date()]).nullish(),
	treatment: z.string().optional(),
	qualifications: z.string().uuid().optional().array().optional(),
	strength_of_knowledge: z.number().default(-1).optional(),
	justification: z.string().optional().nullable(),
	risk_assessment: z.string(),
	threats: z.string().uuid().optional().array().optional(),
	// the edit page binds a single value while the relation stays many-to-many,
	// so accept a scalar and always hand the API a list
	threat_models: z
		.preprocess(
			(value) =>
				value === undefined || value === null || value === ''
					? []
					: Array.isArray(value)
						? value.filter(Boolean)
						: [value],
			z.string().uuid().array()
		)
		.optional(),
	assets: z.string().uuid().optional().array().optional(),
	vulnerabilities: z.string().uuid().optional().array().optional(),
	incidents: z.string().uuid().optional().array().optional(),
	owner: z.string().uuid().optional().array().optional(),
	security_exceptions: z.string().uuid().optional().array().optional(),
	risk_origin: z.string().uuid().optional().nullable(),
	antecedent_scenarios: z.string().uuid().optional().array().optional(),
	filtering_labels: z.string().optional().array().optional(),
	ref_id: z.string().max(100).optional()
});

export const AppliedControlSchema = z.object({
	...NameDescriptionMixin,
	genericcollection: z.preprocess(toArrayPreprocessor, z.array(z.string().optional())).optional(),
	commitment_state: z.string().optional(),
	commitment_notes: z.string().optional().nullable(),
	ref_id: z.string().optional(),
	category: z.string().optional().nullable(),
	csf_function: z.string().optional().nullable(),
	priority: z.number().optional().nullable(),
	status: z.string().optional().default('--'),
	evidences: z.string().optional().array().optional(),
	objectives: z.string().optional().array().optional(),
	requirement_assessments: z.string().optional().array().optional(),
	assets: z.string().optional().array().optional(),
	eta: z.union([z.literal('').transform(() => null), z.iso.date()]).nullish(),
	start_date: z.union([z.literal('').transform(() => null), z.iso.date()]).nullish(),
	expiry_date: z.union([z.literal('').transform(() => null), z.iso.date()]).nullish(),
	link: z
		.string()
		.refine((val) => val === '' || (val.startsWith('http') && URL.canParse(val)), {
			message: "Link must be either empty or a valid URL starting with 'http'"
		})
		.optional(),
	effort: z.string().optional().nullable(),
	control_impact: z.number().optional().nullable(),
	cost: z
		.object({
			currency: z.enum(CURRENCY_SYMBOLS).optional(),
			amortization_period: z.number().min(1).max(50).default(1),
			build: z
				.object({
					fixed_cost: z.number().min(0).default(0),
					people_days: z.number().min(0).default(0)
				})
				.default({ fixed_cost: 0, people_days: 0 }),
			run: z
				.object({
					fixed_cost: z.number().min(0).default(0),
					people_days: z.number().min(0).default(0)
				})
				.default({ fixed_cost: 0, people_days: 0 })
		})
		.optional(),
	folder: z.string(),
	reference_control: z.string().optional().nullable(),
	owner: z.string().uuid().optional().array().optional(),
	security_exceptions: z.string().uuid().optional().array().optional(),
	stakeholders: z.string().uuid().optional().array().optional(),
	progress_field: z.number().optional().default(0),
	filtering_labels: z.string().optional().array().optional(),
	findings: z.string().uuid().optional().array().optional(),
	task_templates: z.string().uuid().optional().array().optional(),
	incidents: z.string().uuid().optional().array().optional(),
	vulnerabilities: z.string().uuid().optional().array().optional(),
	control_documents: z.string().uuid().optional().array().optional(),
	observation: z.string().optional().nullable(),
	integration_config: z.string().optional().nullable(),
	remote_object_id: z.string().optional().nullable(),
	custom_fields: z.record(z.string(), z.any()).optional()
});

export const AppliedControlDuplicateSchema = z.object({
	...AppliedControlSchema.shape,
	duplicate_evidences: z.boolean().optional()
});

export const PolicySchema = AppliedControlSchema.omit({ category: true });

export const RiskAcceptanceSchema = z.object({
	ref_id: z.string().optional(),
	...NameDescriptionMixin,
	folder: z.string(),
	expiry_date: z.union([z.literal('').transform(() => null), z.iso.date()]).nullish(),
	justification: z.string().optional().nullable(),
	approver: z.string().optional().nullable(),
	risk_scenarios: z.array(z.string()),
	submit: z.boolean().optional()
});

export const ValidationFlowSchema = z.object({
	folder: z.string(),
	ref_id: z.string().optional(),
	status: z.string().default('submitted'),
	validation_deadline: z.union([z.literal('').transform(() => null), z.iso.date()]).nullish(),
	request_notes: z.string().optional().nullable(),
	stages: z
		.array(
			z.object({
				name: z.string().default(''),
				mode: z.enum(['any', 'all']).default('any'),
				approvers: z
					.array(z.object({ user: z.string().nullish(), team: z.string().nullish() }))
					.min(1)
			})
		)
		.min(1)
		.default([{ name: '', mode: 'any', approvers: [] }]),
	filtering_labels: z.array(z.string().uuid().optional()).optional(),
	compliance_assessments: z.array(z.string()).optional(),
	risk_assessments: z.array(z.string()).optional(),
	business_impact_analysis: z.array(z.string()).optional(),
	crq_studies: z.array(z.string()).optional(),
	ebios_studies: z.array(z.string()).optional(),
	entity_assessments: z.array(z.string()).optional(),
	findings_assessments: z.array(z.string()).optional(),
	evidences: z.array(z.string()).optional(),
	security_exceptions: z.array(z.string()).optional(),
	policies: z.array(z.string()).optional(),
	processings: z.array(z.string()).optional(),
	accreditations: z.array(z.string()).optional(),
	contracts: z.array(z.string()).optional(),
	requirement_assessments: z.array(z.string()).optional(),
	risk_scenarios: z.array(z.string()).optional(),
	applied_controls: z.array(z.string()).optional(),
	assets: z.array(z.string()).optional(),
	findings: z.array(z.string()).optional(),
	vulnerabilities: z.array(z.string()).optional()
});

export const ReferenceControlSchema = z.object({
	...NameDescriptionMixin,
	provider: z.string().optional().nullable(),
	category: z.string().optional().nullable(),
	csf_function: z.string().optional().nullable(),
	folder: z.string(),
	ref_id: z.string().optional(),
	annotation: z.string().optional().nullable(),
	filtering_labels: z.string().optional().array().optional(),
	findings: z.string().uuid().optional().array().optional()
});

export const AssetSchema = z.object({
	...NameDescriptionMixin,
	type: z.string().default('PR'),
	folder: z.string(),
	asset_class: z.string().optional(),
	lifecycle_stage: z.string().uuid().optional().nullable(),
	parent_assets: z.string().optional().array().optional(),
	support_assets: z.string().optional().array().optional(),
	security_objectives: z
		.object({
			objectives: z
				.record(
					z.string(),
					z.object({
						value: z.number().nonnegative().optional(),
						is_enabled: z.boolean().default(false)
					})
				)
				.optional()
		})
		.optional(),
	disaster_recovery_objectives: z
		.object({
			objectives: z
				.record(
					z.string(),
					z.object({
						value: z.number().nonnegative().optional()
					})
				)
				.optional()
		})
		.optional(),
	security_capabilities: z
		.object({
			objectives: z
				.record(
					z.string(),
					z.object({
						value: z.number().nonnegative().optional(),
						is_enabled: z.boolean().default(false)
					})
				)
				.optional()
		})
		.optional(),
	recovery_capabilities: z
		.object({
			objectives: z
				.record(
					z.string(),
					z.object({
						value: z.number().nonnegative().optional()
					})
				)
				.optional()
		})
		.optional(),
	reference_link: z
		.string()
		.refine((val) => val === '' || (val.startsWith('http') && URL.canParse(val)), {
			message: "Link must be either empty or a valid URL starting with 'http'"
		})
		.optional(),

	owner: z.string().uuid().optional().array().optional(),
	filtering_labels: z.string().optional().array().optional(),
	ebios_rm_studies: z.string().uuid().optional().array().optional(),
	security_exceptions: z.string().uuid().optional().array().optional(),
	documents: z.string().uuid().optional().array().optional(),
	ref_id: z.string().max(100).optional(),
	observation: z.string().optional().nullable(),
	overridden_children_capabilities: z.string().uuid().optional().array().optional(),
	solutions: z.string().uuid().optional().array().optional(),
	applied_controls: z.string().uuid().optional().array().optional(),
	vulnerabilities: z.string().uuid().optional().array().optional(),
	incidents: z.string().uuid().optional().array().optional(),
	organisation_objectives: z.string().uuid().optional().array().optional(),
	is_internet_facing: z.boolean().default(false),
	is_crown_jewel: z.boolean().default(false),
	is_business_function: z.boolean().default(false),
	dora_licenced_activity: z.string().optional().nullable(),
	dora_criticality_assessment: z.string().default('eba_BT:x21'),
	dora_criticality_justification: z.string().optional().nullable(),
	dora_discontinuing_impact: z.string().default('eba_ZZ:x799'),
	custom_fields: z.record(z.string(), z.any()).optional()
});

export const FilteringLabelSchema = z.object({
	label: z.string()
});

export const RequirementAssessmentSchema = z.object({
	answers: jsonSchema.optional().nullable(),
	status: z.string(),
	result: z.string(),
	extended_result: z.string().optional().nullable(),
	is_scored: z.boolean().optional(),
	is_score_overridden: z.boolean().optional(),
	score: z.number().optional().nullable(),
	documentation_score: z.number().optional().nullable(),
	comment: z.string().optional().nullable(),
	folder: z.string(),
	evidences: z.array(z.string().uuid().optional()).optional(),
	compliance_assessment: z.string(),
	applied_controls: z.array(z.string().uuid().optional()).optional(),
	task_templates: z.array(z.string().uuid().optional()).optional(),
	observation: z.string().optional().nullable(),
	respondent_alignment: z.string().optional().nullable(),
	security_exceptions: z.string().uuid().optional().array().optional(),
	findings: z.string().uuid().optional().array().optional(),
	noRedirect: z.boolean().default(false),
	nextRequirementAssessmentId: z.string().uuid().optional().nullable()
});

export const UserEditSchema = z.object({
	email: z.string().email(),
	language: z.string().optional().default(''),
	first_name: z.string().optional(),
	last_name: z.string().optional(),
	is_active: z.boolean().optional(),
	keep_local_login: z.boolean().optional(),
	can_connect_apps: z.boolean().optional(),
	can_use_pat: z.boolean().optional(),
	has_mfa_enabled: z.boolean().optional(),
	user_groups: z.array(z.string().uuid().optional()).optional(),
	observation: z.string().optional().nullable(),
	expiry_date: z.union([z.literal('').transform(() => null), z.iso.date()]).nullish()
});

export const UserCreateSchema = z.object({
	email: z.string().email(),
	language: z.string().optional().default(''),
	user_groups: z.array(z.string().uuid().optional()).optional(),
	can_connect_apps: z.boolean().optional(),
	can_use_pat: z.boolean().optional().default(true),
	observation: z.string().optional().nullable(),
	expiry_date: z
		.union([z.literal('').transform(() => null), z.iso.date()])
		.nullish()
		.refine(
			(val) => {
				if (!val) return true; // Allow null/undefined values
				const expiryDate = new Date(val);
				const today = new Date();
				today.setHours(0, 0, 0, 0); // Set to start of today to allow today's date
				return expiryDate >= today;
			},
			{
				message: 'Expiry date cannot be in the past'
			}
		)
});

export const ChangePasswordSchema = z.object({
	old_password: z.string(),
	new_password: z.string(),
	confirm_new_password: z.string()
});

export const ResetPasswordSchema = z.object({
	new_password: z.string(),
	confirm_new_password: z.string()
});

export const SetPasswordSchema = z.object({
	user: z.string(),
	new_password: z.string(),
	confirm_new_password: z.string()
});

export const ComplianceAssessmentSchema = z.object({
	filtering_labels: z.string().optional().array().optional(),
	...NameDescriptionMixin,
	genericcollection: z.preprocess(toArrayPreprocessor, z.array(z.string().optional())).optional(),
	version: z.string().optional().default('1.0'),
	ref_id: z.string().optional(),
	folder: z.string(),
	perimeter: z.string().optional().nullable(),
	status: z.string().optional().nullable(),
	selected_implementation_groups: z.array(z.string().optional()).optional(),
	framework: z.string(),
	field_visibility: z
		.record(
			z.string(),
			z.object({
				auditor: z.enum(['edit', 'read', 'hidden']),
				respondent: z.enum(['edit', 'read', 'hidden'])
			})
		)
		.optional()
		.default({}),
	score_calculation_method: z.string().optional().default('average'),
	score_scale_preset: z.string().optional().nullable(),
	confirm_rescale: z.boolean().optional().default(false),
	min_score: z.number().int().optional().nullable(),
	max_score: z.number().int().optional().nullable(),
	scores_definition: z
		.array(
			z.looseObject({
				score: z.number().int(),
				name: z.string().optional().nullable(),
				description: z.string().optional().nullable(),
				description_doc: z.string().optional().nullable(),
				translations: z
					.record(
						z.string(),
						z.looseObject({
							name: z.string().optional().nullable(),
							description: z.string().optional().nullable(),
							description_doc: z.string().optional().nullable()
						})
					)
					.optional()
					.nullable()
			})
		)
		.optional()
		.nullable(),
	target_score: z.number().optional().nullable(),
	anchor_na_to_target: z.boolean().optional().default(false),
	eta: z.union([z.literal('').transform(() => null), z.iso.date()]).nullish(),
	due_date: z.union([z.literal('').transform(() => null), z.iso.date()]).nullish(),
	authors: z.array(z.string().optional()).optional(),
	reviewers: z.array(z.string().optional()).optional(),
	baseline: z.string().optional().nullable(),
	reset_status: z.boolean().optional().default(false),
	create_applied_controls_from_suggestions: z.boolean().optional().default(false),
	observation: z.string().optional().nullable(),
	ebios_rm_studies: z.string().uuid().optional().array().optional(),
	assets: z.string().uuid().optional().array().optional(),
	evidences: z.string().uuid().optional().array().optional(),
	is_locked: z.boolean().optional().default(false),
	auto_sync: z.boolean().optional().default(false)
});

export const CampaignSchema = z.object({
	...NameDescriptionMixin,
	kind: z.string().default('internal'),
	frameworks: z.array(z.string()),
	selected_implementation_groups: z
		.array(z.object({ value: z.string(), framework: z.string() }))
		.optional(),
	perimeters: z.array(z.string()).optional(),
	entities: z.array(z.string()).optional(),
	status: z.string().optional().nullable(),
	start_date: z.union([z.literal('').transform(() => null), z.iso.date()]).nullish(),
	due_date: z.union([z.literal('').transform(() => null), z.iso.date()]).nullish(),
	folder: z.string()
});

export const EvidenceSchema = z.object({
	ref_id: z.string().optional(),
	...NameDescriptionMixin,
	attachment: z.any().optional().nullable(),
	folder: z.string(),
	applied_controls: z.preprocess(toArrayPreprocessor, z.array(z.string().optional())).optional(),
	requirement_assessments: z.string().optional().array().optional(),
	findings: z.string().optional().array().optional(),
	findings_assessments: z
		.preprocess(toArrayPreprocessor, z.array(z.string().optional()))
		.optional(),
	security_exceptions: z.preprocess(toArrayPreprocessor, z.array(z.string().optional())).optional(),
	timeline_entries: z.string().optional().array().optional(),
	contracts: z.preprocess(toArrayPreprocessor, z.array(z.string().optional())).optional(),
	task_templates: z.preprocess(toArrayPreprocessor, z.array(z.string().optional())).optional(),
	vulnerabilities: z.string().uuid().optional().array().optional(),
	genericcollection: z.preprocess(toArrayPreprocessor, z.array(z.string().optional())).optional(),
	link: z
		.string()
		.refine((val) => val === '' || (val.startsWith('http') && URL.canParse(val)), {
			message: "Link must be either empty or a valid URL starting with 'http'"
		})
		.optional(),
	filtering_labels: z.string().optional().array().optional(),
	owner: z.string().optional().array().optional(),
	status: z.string().optional().default('draft'),
	expiry_date: z.union([z.literal('').transform(() => null), z.iso.date()]).nullish()
});

export const EvidenceRevisionSchema = z.object({
	folder: z.string().uuid(),
	evidence: z.string().uuid(),
	task_node: z.string().uuid().nullable(),
	attachment: z.any().optional().nullable(),
	link: z
		.string()
		.refine((val) => val === '' || (val.startsWith('http') && URL.canParse(val)), {
			message: "Link must be either empty or a valid URL starting with 'http'"
		})
		.optional(),
	observation: z.string().optional().nullable()
});

export const GeneralSettingsSchema = z.object({
	security_objective_scale: z.string(),
	organisation_score_scale: z
		.object({
			score_scale_preset: z.string().nullable(),
			min_score: z.number().int(),
			max_score: z.number().int(),
			scores_definition: z.array(z.any())
		})
		.optional(),
	ebios_radar_green_zone_radius: z.number(),
	ebios_radar_yellow_zone_radius: z.number(),
	ebios_radar_red_zone_radius: z.number(),
	notifications_enable_mailing: z.boolean().default(false),
	interface_agg_scenario_matrix: z.boolean().optional(),
	risk_matrix_swap_axes: z.boolean().default(false).optional(),
	risk_matrix_flip_vertical: z.boolean().default(false).optional(),
	risk_matrix_labels: z.enum(['ISO', 'EBIOS']).default('ISO').optional(),
	audit_tree_aggregation_strategy: z
		.enum(['none', 'parent_wins', 'child_wins', 'best_case', 'worst_case'])
		.default('none')
		.optional(),
	default_landing: z.enum(['analytics', 'respondent', 'portal']).default('analytics').optional(),
	disable_partially_compliant_result: z.boolean().default(false).optional(),
	documentation_score_first: z.boolean().default(false).optional(),
	use_risk_category_label: z.boolean().default(false).optional(),
	quick_form_answering_mode: z.enum(['classic', 'modern']).default('classic').optional(),
	personal_folders_parent: z.string().uuid().optional().nullable(),
	currency: z.enum(CURRENCY_SYMBOLS).default('€'),
	daily_rate: z.number().default(500).optional(),
	mapping_max_depth: z.coerce.number().int().min(2).max(5).default(3).optional(),
	allow_self_validation: z.boolean().default(false).optional(),
	allow_same_validation_approver: z.boolean().default(false).optional(),
	evidence_four_eyes: z.boolean().default(false).optional(),
	auto_lock_overdue_assessments: z.boolean().default(false).optional(),
	auto_ref_id: z.boolean().default(false).optional(),
	auto_ref_id_prefixes: z.record(z.string(), z.string()).default({}).optional(),
	show_warning_external_links: z.boolean().default(true).optional(),
	show_get_started: z.boolean().default(true).optional(),
	personal_folders: z.boolean().default(false).optional(),
	allow_assignments_to_entities: z.boolean().default(false).optional(),
	enforce_mfa: z.boolean().default(false).optional(),
	default_can_use_pat: z.boolean().default(true).optional(),
	default_language: z.string().default('en').optional(),
	default_date_format: z.string().default('auto').optional(),
	report_timezone: z.string().default('UTC').optional(),
	default_packager: z
		.string()
		// eslint-disable-next-line no-useless-escape
		.regex(/^[a-z0-9_\-]+$/)
		.default('custom')
		.optional(),
	llm_provider: z.string().default('ollama').optional(),
	ollama_base_url: z.string().default('http://localhost:11434').optional(),
	ollama_model: z.string().default('mistral').optional(),
	ollama_embed_model: z.string().default('snowflake-arctic-embed2').optional(),
	embedding_backend: z.string().default('sentence-transformers').optional(),
	chat_system_prompt: z.string().default('').optional(),
	openai_api_base: z.string().default('http://localhost:1234/v1').optional(),
	openai_model: z.string().default('').optional(),
	openai_api_key: z.string().default('').optional(),
	chat_temperature_enabled: z.boolean().default(true).optional(),
	chat_temperature: z.coerce.number().min(0).max(2).default(0).optional()
});

export const SecIntelFeedsSchema = z.object({
	kev_feed_enabled: z.boolean().optional(),
	epss_feed_enabled: z.boolean().optional(),
	nvd_enrich_enabled: z.boolean().optional(),
	network_timeout: z.number().int().min(5).max(120).optional()
});

export const VulnerabilitySlaSchema = z.object({
	sla_anchor: z.string().optional(),
	critical: z.coerce.number().int().min(0).optional().nullable(),
	high: z.coerce.number().int().min(0).optional().nullable(),
	medium: z.coerce.number().int().min(0).optional().nullable(),
	low: z.coerce.number().int().min(0).optional().nullable(),
	info: z.coerce.number().int().min(0).optional().nullable()
});

export const FeatureFlagsSchema = z.object({
	xrays: z.boolean().optional(),
	incidents: z.boolean().optional(),
	tasks: z.boolean().optional(),
	control_plan: z.boolean().optional(),
	risk_acceptances: z.boolean().optional(),
	exceptions: z.boolean().optional(),
	follow_up: z.boolean().optional(),
	scoring_assistant: z.boolean().optional(),
	vulnerabilities: z.boolean().optional(),
	compliance: z.boolean().optional(),
	audit_tree_inheritance: z.boolean().optional(),
	campaigns: z.boolean().optional(),
	tprm: z.boolean().optional(),
	ebiosrm: z.boolean().optional(),
	privacy: z.boolean().optional(),
	experimental: z.boolean().optional(),
	inherent_risk: z.boolean().optional(),
	organisation_objectives: z.boolean().optional(),
	organisation_issues: z.boolean().optional(),
	quantitative_risk_studies: z.boolean().optional(),
	threat_modeling: z.boolean().optional(),
	ttps: z.boolean().optional(),
	terminologies: z.boolean().optional(),
	custom_fields: z.boolean().optional(),
	bia: z.boolean().optional(),
	project_management: z.boolean().optional(),
	generic_collections: z.boolean().optional(),
	accreditations: z.boolean().optional(),
	projects: z.boolean().optional(),
	responsibility_matrices: z.boolean().optional(),
	risk_management: z.boolean().optional(),
	contracts: z.boolean().optional(),
	reports: z.boolean().optional(),
	validation_flows: z.boolean().optional(),
	focus_mode: z.boolean().optional(),
	idp_groups: z.boolean().optional(),
	mcp: z.boolean().optional(),
	mcp_write: z.boolean().optional(),
	service_accounts: z.boolean().optional(),
	outgoing_webhooks: z.boolean().optional(),
	workflows: z.boolean().optional(),
	audit_log_forwarding: z.boolean().optional(),
	metrology: z.boolean().optional(),
	personal_data: z.boolean().optional(),
	purposes: z.boolean().optional(),
	right_requests: z.boolean().optional(),
	data_breaches: z.boolean().optional(),
	dpias: z.boolean().optional(),
	chat_mode: z.boolean().optional(),
	auditee_mode: z.boolean().optional(),
	quick_forms: z.boolean().optional(),
	advanced_analytics: z.boolean().optional(),
	comments: z.boolean().optional(),
	notification_center: z.boolean().optional(),
	relations_graph: z.boolean().optional(),
	journeys: z.boolean().optional(),
	policy_documents: z.boolean().optional(),
	document_management: z.boolean().optional(),
	security_advisories: z.boolean().optional(),
	vulnerability_sla: z.boolean().optional(),
	cwes: z.boolean().optional(),
	object_audit_trail: z.boolean().optional(),
	custom_portals: z.boolean().optional(),
	posture_assessments: z.boolean().optional(),
	commitment_management: z.boolean().optional(),
	findings_from_requirements: z.boolean().optional(),
	dora: z.boolean().optional(),
	nis2: z.boolean().optional(),
	external_ratings: z.boolean().optional(),
	jit_provisioning: z.boolean().optional()
});

export const PortalSettingsSchema = z.object({
	enabled: z.boolean().default(true),
	is_default: z.boolean().default(false),
	order: z.number().default(0),
	audience_groups: z.array(z.string().uuid()).optional(),
	is_public: z.boolean().default(false),
	is_primary: z.boolean().default(false),
	access_terms: z.string().max(5000).default(''),
	access_link_days: z.number().default(7),
	branding: z
		.object({
			logo_url: z.string().optional(),
			accent_color: z.string().optional(),
			tagline: z.string().optional(),
			description: z.string().optional(),
			contact_email: z.string().optional(),
			indexable: z.boolean().optional()
		})
		.default({})
});

export const SnapshotCreateSchema = z.object({
	name: z.string(),
	folder: z.string().uuid().optional(),
	source_audit: z.string().uuid(),
	implementation_groups: z.string().optional().array().optional(),
	show_requirements: z.boolean().default(false)
});

export const SnapshotEditSchema = z.object({
	id: z.string().uuid(),
	name: z.string(),
	implementation_groups: z.string().optional().array().optional(),
	display_mode: z.enum(['both', 'score', 'result']).default('both'),
	show_requirements: z.boolean().default(false)
});

export const SSOSettingsSchema = z.object({
	is_enabled: z.boolean().default(false).optional(),
	force_sso: z.boolean().default(false).optional(),
	slo_enabled: z.boolean().default(false).optional(),
	auto_login: z.boolean().default(false).optional(),
	jit_provisioning_enabled: z.boolean().default(false).optional(),
	default_user_groups: z.array(z.string().uuid()).optional(),
	provider: z.string().default('saml'),
	provider_id: z.string().optional(),
	provider_name: z.string().optional(),
	client_id: z.string(),
	secret: z.string().optional(),

	// SAML specific fields
	attribute_mapping_uid: z
		.preprocess(toArrayPreprocessor, z.array(z.string().optional()))
		.optional(),
	attribute_mapping_email_verified: z
		.preprocess(toArrayPreprocessor, z.array(z.string().optional()))
		.optional(),
	attribute_mapping_email: z
		.preprocess(toArrayPreprocessor, z.array(z.string().optional()))
		.optional(),
	attribute_mapping_groups: z
		.preprocess(toArrayPreprocessor, z.array(z.string().optional()))
		.optional(),
	idp_entity_id: z.string().optional(),
	metadata_url: z.string().optional(),
	sso_url: z.string().optional().nullable(),
	slo_url: z.string().optional().nullable(),
	x509cert: z.string().optional(),
	sp_entity_id: z.string().optional(),
	allow_repeat_attribute_name: z.boolean().optional().nullable(),
	allow_single_label_domains: z.boolean().optional().nullable(),
	authn_request_signed: z.boolean().optional().nullable(),
	digest_algorithm: z.string().optional().nullable(),
	logout_request_signed: z.boolean().optional().nullable(),
	logout_response_signed: z.boolean().optional().nullable(),
	metadata_signed: z.boolean().optional().nullable(),
	name_id_encrypted: z.boolean().optional().nullable(),
	reject_deprecated_algorithm: z.boolean().optional().nullable(),
	reject_idp_initiated_sso: z.boolean().optional().nullable(),
	trust_name_id_as_email: z.boolean().optional().default(false),
	signature_algorithm: z.string().optional().nullable(),
	want_assertion_encrypted: z.boolean().optional().nullable(),
	want_assertion_signed: z.boolean().optional().nullable(),
	want_attribute_statement: z.boolean().optional().nullable(),
	want_message_signed: z.boolean().optional().nullable(),
	want_name_id: z.boolean().optional().nullable(),
	want_name_id_encrypted: z.boolean().optional().nullable(),
	sp_x509cert: z.string().optional(),
	sp_private_key: z.string().optional(),
	server_url: z.string().optional().nullable(),
	token_auth_method: z
		.enum([
			'client_secret_basic',
			'client_secret_post',
			'client_secret_jwt',
			'private_key_jwt',
			'none'
		])
		.optional()
		.nullable(),
	oauth_pkce_enabled: z.boolean().optional().default(false),
	trust_email_without_verified_claim: z.boolean().optional().default(false),
	additional_scopes: z
		.string()
		.trim()
		.max(1000)
		.regex(
			/^(?:[\x21\x23-\x2b\x2d-\x5b\x5d-\x7e]+(?:[ \t]*,[ \t]*[\x21\x23-\x2b\x2d-\x5b\x5d-\x7e]+)*)?$/
		)
		.optional()
});

export const EntitiesSchema = z.object({
	...NameDescriptionMixin,
	folder: z.string(),
	ref_id: z.string().optional(),
	is_active: z.boolean().optional().default(true),
	parent_entity: z.string().optional().nullable(),
	mission: z.string().optional(),
	reference_link: z
		.string()
		.refine((val) => val === '' || (val.startsWith('http') && URL.canParse(val)), {
			message: "Link must be either empty or a valid URL starting with 'http'"
		})
		.optional(),
	relationship: z.string().optional().array().optional(),
	legal_identifiers: z.record(z.string(), z.string()).optional(),
	address: z.string().optional(),
	country: z.string().nullish(),
	currency: z.string().nullish(),
	dora_entity_type: z.string().nullish(),
	dora_entity_hierarchy: z.string().nullish(),
	dora_assets_value: z.number().optional().nullable(),
	dora_competent_authority: z.string().optional(),
	dora_provider_person_type: z.string().nullish(),
	default_dependency: z.number().optional(),
	default_penetration: z.number().optional(),
	default_maturity: z.number().optional(),
	default_trust: z.number().optional(),
	filtering_labels: z.array(z.string()).optional(),
	tier: z.string().optional().nullable(),
	tier_note: z.string().optional()
});

export const tierSchema = z.object({
	...NameDescriptionMixin,
	hexcolor: z.string().optional(),
	is_visible: z.boolean().optional().default(true)
});

export const EntityAssessmentSchema = z.object({
	ref_id: z.string().optional(),
	filtering_labels: z.string().optional().array().optional(),
	...NameDescriptionMixin,
	genericcollection: z.preprocess(toArrayPreprocessor, z.array(z.string().optional())).optional(),
	create_audit: z.boolean().optional().default(false),
	link_audit: z.string().optional().nullable(),
	framework: z.string().optional(),
	selected_implementation_groups: z.array(z.string().optional()).optional(),
	field_visibility: z
		.record(
			z.string(),
			z.object({
				auditor: z.enum(['edit', 'read', 'hidden']),
				respondent: z.enum(['edit', 'read', 'hidden'])
			})
		)
		.optional()
		.default({}),
	version: z.string().optional().default('0.1'),
	folder: z.string(),
	perimeter: z.string().optional().nullable(),
	status: z.string().optional().nullable(),
	eta: z.union([z.literal('').transform(() => null), z.iso.date()]).nullish(),
	due_date: z.union([z.literal('').transform(() => null), z.iso.date()]).nullish(),
	authors: z.array(z.string().optional()).optional(),
	representatives: z.array(z.string().optional()).optional(),
	reviewers: z.array(z.string().optional()).optional(),
	entity: z.string(),
	solutions: z.array(z.string().optional()).optional(),
	compliance_assessment: z.string().optional(),
	evidence: z.string().optional(),
	conclusion: z.string().optional().nullable(),
	expiry_date: z.union([z.literal('').transform(() => null), z.iso.date()]).nullish(),
	penetration: z.number().optional(),
	dependency: z.number().optional(),
	maturity: z.number().optional(),
	trust: z.number().optional(),
	observation: z.string().optional().nullable(),
	reference_link: z
		.string()
		.refine((val) => val === '' || (val.startsWith('http') && URL.canParse(val)), {
			message: "Link must be either empty or a valid URL starting with 'http'"
		})
		.optional(),
	custom_fields: z.record(z.string(), z.any()).optional()
});

export const solutionSchema = z.object({
	...NameDescriptionMixin,
	provider_entity: z.string(),
	ref_id: z.string().optional(),
	is_active: z.boolean().optional().default(true),
	tier: z.string().uuid().optional().nullable(),
	tier_note: z.string().optional(),
	owner: z.string().uuid().optional().array().optional(),
	assets: z.string().uuid().optional().array().optional(),
	filtering_labels: z.string().optional().array().optional(),
	dora_ict_service_type: z.string().nullish(),
	storage_of_data: z.boolean().optional().default(false),
	data_location_storage: z.string().nullish(),
	data_location_processing: z.string().nullish(),
	dora_data_sensitiveness: z.string().nullish(),
	dora_reliance_level: z.string().nullish(),
	dora_substitutability: z.string().nullish(),
	dora_non_substitutability_reason: z.string().nullish(),
	dora_has_exit_plan: z.string().nullish(),
	dora_reintegration_possibility: z.string().nullish(),
	dora_discontinuing_impact: z.string().nullish(),
	dora_alternative_providers_identified: z.string().nullish(),
	dora_alternative_providers: z.string().optional(),
	subcontracting_chain: z
		.array(
			z.object({
				subcontractor: z.string().uuid(),
				recipient: z.string().uuid().nullish()
			})
		)
		.optional()
});

export const representativeSchema = z.object({
	create_user: z.boolean().optional().default(false),
	language: z.string().optional().default(''),
	email: z.string().email(),
	entity: z.string(),
	first_name: z.string().optional(),
	last_name: z.string().optional(),
	phone: z.string().optional(),
	role: z.string().optional(),
	description: z.string().optional(),
	is_preferred: z.boolean().optional().default(false)
});

export const entityScoreSchema = z.object({
	entity: z.string(),
	provider: z.string(),
	score: z.number(),
	scale_max: z.number().default(100),
	grade: z.string().optional(),
	as_of: z.iso.date(),
	url: z
		.string()
		.refine((val) => val === '' || (val.startsWith('http') && URL.canParse(val)), {
			message: "Link must be either empty or a valid URL starting with 'http'"
		})
		.optional(),
	observation: z.string().optional().nullable(),
	filtering_labels: z.array(z.string()).optional()
});

export const contractSchema = z.object({
	...NameDescriptionMixin,
	folder: z.string(),
	filtering_labels: z.array(z.string()).optional(),
	owner: z.array(z.string().optional()).optional(),
	provider_entity: z.string().optional(),
	beneficiary_entity: z.string().optional(),
	evidences: z.array(z.string().optional()).optional(),
	solutions: z.array(z.string().optional()).optional(),
	status: z.string().optional().default('draft'),
	start_date: z.union([z.literal('').transform(() => null), z.iso.date()]).nullish(),
	end_date: z.union([z.literal('').transform(() => null), z.iso.date()]).nullish(),
	ref_id: z.string().optional(),
	dora_contractual_arrangement: z.string().default('eba_CO:x1'),
	currency: z.string().optional(),
	annual_expense: z.number().optional().nullable(),
	termination_reason: z.string().optional(),
	is_intragroup: z.boolean().optional().default(false),
	dora_exclude: z.boolean().optional().default(false),
	overarching_contract: z.string().optional().nullable(),
	governing_law_country: z.string().optional(),
	notice_period_entity: z.number().optional().nullable(),
	notice_period_provider: z.number().optional().nullable()
});

export const vulnerabilitySchema = z.object({
	...NameDescriptionMixin,
	folder: z.string(),
	ref_id: z.string().optional().default(''),
	status: z.string().default('--'),
	severity: z.number().default(-1).optional(),
	detected_at: z.union([z.literal('').transform(() => null), z.iso.date()]).nullish(),
	eta: z.union([z.literal('').transform(() => null), z.iso.date()]).nullish(),
	due_date: z.union([z.literal('').transform(() => null), z.iso.date()]).nullish(),
	remediated_at: z.union([z.literal('').transform(() => null), z.iso.date()]).nullish(),
	observation: z.string().optional().nullable(),
	owner: z.string().uuid().optional().array().optional(),
	assets: z.string().uuid().optional().array().optional(),
	applied_controls: z.string().uuid().optional().array().optional(),
	evidences: z.string().uuid().optional().array().optional(),
	incidents: z.string().uuid().optional().array().optional(),
	task_templates: z.string().uuid().optional().array().optional(),
	security_exceptions: z.string().uuid().optional().array().optional(),
	security_advisories: z.string().uuid().optional().array().optional(),
	cwes: z.string().uuid().optional().array().optional(),
	filtering_labels: z.string().optional().array().optional(),
	findings: z.string().uuid().optional().array().optional()
});

export const BusinessImpactAnalysisSchema = z.object({
	filtering_labels: z.string().optional().array().optional(),
	...NameDescriptionMixin,
	genericcollection: z.preprocess(toArrayPreprocessor, z.array(z.string().optional())).optional(),
	version: z.string().optional().default('0.1'),
	folder: z.string(),
	perimeter: z.string().optional().nullable(),
	status: z.string().optional().nullable(),
	ref_id: z.string().optional(),
	risk_matrix: z.string(),
	eta: z.union([z.literal('').transform(() => null), z.iso.date()]).nullish(),
	due_date: z.union([z.literal('').transform(() => null), z.iso.date()]).nullish(),
	authors: z.array(z.string().optional()).optional(),
	reviewers: z.array(z.string().optional()).optional(),
	is_locked: z.boolean().optional().default(false)
});

export const AssetAssessmentSchema = z.object({
	bia: z.string(),
	asset: z.string(),
	associated_controls: z.array(z.string().optional()).optional(),
	dependencies: z.array(z.string().optional()).optional(),
	recovery_documented: z.boolean().default(false),
	recovery_tested: z.boolean().default(false),
	recovery_targets_met: z.boolean().default(false),
	evidences: z.array(z.string().optional()).optional(),
	observation: z.string().optional()
});

export const EscalationThresholdSchema = z.object({
	asset_assessment: z.string(),
	point_in_time: z.number(),
	qualifications: z.string().uuid().optional().array().optional(),
	quanti_impact_unit: z.string().optional().default('currency'),
	quali_impact: z.number().optional().default(-1),
	quanti_impact: z.number().optional(),
	justification: z.string().optional()
});
export const processingSchema = z.object({
	...NameDescriptionMixin,
	folder: z.string(),
	ref_id: z.string().optional().default(''),
	filtering_labels: z.string().optional().array().optional(),
	status: z.string().optional(),
	dpia_required: z.boolean().optional(),
	dpia_reference: z.string().optional(),
	role: z.string().optional(),
	controllers: z.string().uuid().optional().array().optional(),
	nature: z.string().optional().array().optional(),
	associated_controls: z.array(z.string().optional()).optional(),
	evidences: z.string().optional().array().optional(),
	assigned_to: z.string().uuid().optional().array().optional(),
	perimeters: z.string().uuid().optional().array().optional()
});

export const rightRequestSchema = z.object({
	...NameDescriptionMixin,
	folder: z.string(),
	ref_id: z.string().optional().default(''),
	owner: z.string().uuid().optional().array().optional(),
	requested_on: z
		.string()
		.min(1)
		.default(() => new Date().toISOString().split('T')[0]),
	due_date: z.string().optional(),
	request_type: z.string(),
	status: z.string(),
	observation: z.string().optional(),
	processings: z.array(z.string()).optional().default([])
});

export const dataBreachSchema = z.object({
	...NameDescriptionMixin,
	folder: z.string(),
	ref_id: z.string().optional().default(''),
	assigned_to: z.string().uuid().optional().array().optional(),
	discovered_on: z
		.string()
		.min(1)
		.default(() => new Date().toISOString()),
	breach_type: z.string(),
	risk_level: z.string(),
	status: z.string(),
	affected_subjects_count: z.number().optional().default(0),
	affected_processings: z.array(z.string()).optional().default([]),
	affected_personal_data: z.array(z.string()).optional().default([]),
	affected_personal_data_count: z.number().optional().default(0),
	authorities: z.array(z.string()).optional().default([]),
	authority_notified_on: z.string().optional(),
	authority_notification_ref: z.string().optional(),
	subjects_notified_on: z.string().optional(),
	potential_consequences: z.string().optional(),
	remediation_measures: z.array(z.string()).optional().default([]),
	evidences: z.string().optional().array().optional(),
	incident: z.string().optional(),
	reference_link: z.string().url().optional().or(z.literal('')),
	observation: z.string().optional()
});

export const purposeSchema = z.object({
	...NameDescriptionMixin,
	name: z.string().max(200).optional(),
	ref_id: z.string().optional().default(''),
	legal_basis: z.string(),
	article_9_condition: z.string().optional().nullable(),
	is_main: z.boolean().optional().default(false),
	processing: z.string()
});
export const dataSubjectSchema = z.object({
	...NameDescriptionMixin,
	name: z.string().max(200).optional(),
	ref_id: z.string().optional().default(''),
	category: z.string(),
	processing: z.string()
});
export const dataRecipientSchema = z.object({
	...NameDescriptionMixin,
	name: z.string().max(200).optional(),
	ref_id: z.string().optional().default(''),
	category: z.string(),
	processing: z.string()
});
export const dataContractorSchema = z.object({
	...NameDescriptionMixin,
	name: z.string().max(200).optional(),
	ref_id: z.string().optional().default(''),
	relationship_type: z.string(),
	country: z.string(),
	documentation_link: z
		.string()
		.refine((val) => val === '' || (val.startsWith('http') && URL.canParse(val)), {
			message: "Link must be either empty or a valid URL starting with 'http'"
		})
		.optional(),
	processing: z.string(),
	entity: z.string().optional()
});
export const dataTransferSchema = z.object({
	...NameDescriptionMixin,
	name: z.string().max(200).optional(),
	ref_id: z.string().optional().default(''),
	country: z.string(),
	documentation_link: z
		.string()
		.refine((val) => val === '' || (val.startsWith('http') && URL.canParse(val)), {
			message: "Link must be either empty or a valid URL starting with 'http'"
		})
		.optional(),
	transfer_mechanism: z.string().optional(),
	guarantees: z.string().optional(),
	processing: z.string(),
	entity: z.string().optional()
});

export const personalDataSchema = z.object({
	...NameDescriptionMixin,
	name: z.string().max(200).optional(),
	category: z.string(),
	retention: z.string().optional(),
	deletion_policy: z.string().optional(),
	is_sensitive: z.boolean().optional(),
	processing: z.string(),
	assets: z.string().uuid().optional().array().optional()
});

export const organisationObjectiveSchema = z.object({
	...NameDescriptionMixin,
	ref_id: z.string().optional().default(''),
	folder: z.string(),
	status: z.string().optional().default('draft'),
	health: z.string().optional(),
	assigned_to: z.string().optional().array().optional(),
	issues: z.string().uuid().optional().array().optional(),
	assets: z.string().uuid().optional().array().optional(),
	tasks: z.string().uuid().optional().array().optional(),
	metrics: z.string().uuid().optional().array().optional(),
	applied_controls: z.string().uuid().optional().array().optional(),
	observation: z.string().optional().nullable(),
	is_active: z.boolean().optional().default(true),
	start_date: z.union([z.literal('').transform(() => null), z.iso.date()]).nullish(),
	eta: z.union([z.literal('').transform(() => null), z.iso.date()]).nullish(),
	due_date: z.union([z.literal('').transform(() => null), z.iso.date()]).nullish(),
	closing_date: z.union([z.literal('').transform(() => null), z.iso.date()]).nullish()
});

export const OrganisationObjectiveDuplicateSchema = z.object({
	...organisationObjectiveSchema.shape
});

export const organisationIssueSchema = z.object({
	...NameDescriptionMixin,
	folder: z.string(),
	ref_id: z.string().optional().default(''),
	observation: z.string().optional().nullable(),
	category: z.string().optional(),
	status: z.string().optional().default('draft'),
	origin: z.string().optional(),
	assets: z.string().uuid().optional().array().optional(),
	objectives: z.string().uuid().optional().array().optional(),
	start_date: z.union([z.literal('').transform(() => null), z.iso.date()]).nullish(),
	expiration_date: z.union([z.literal('').transform(() => null), z.iso.date()]).nullish()
});

export const quantitativeRiskStudySchema = z.object({
	filtering_labels: z.string().optional().array().optional(),
	...NameDescriptionMixin,
	genericcollection: z.preprocess(toArrayPreprocessor, z.array(z.string().optional())).optional(),
	ref_id: z.string().optional(),
	status: z.string().optional().nullable(),
	distribution_model: z.string().optional().default('lognormal_ci90'),
	authors: z.array(z.string().optional()).optional(),
	reviewers: z.array(z.string().optional()).optional(),
	observation: z.string().optional().nullable(),
	risk_tolerance: z
		.object({
			points: z
				.object({
					point1: z
						.object({
							probability: z.number().min(0.01).max(0.99).optional().nullable(),
							acceptable_loss: z.number().min(1).optional().nullable()
						})
						.default({ probability: 0.99 })
						.optional(),
					point2: z
						.object({
							probability: z.number().min(0.01).max(0.99).optional().nullable(),
							acceptable_loss: z.number().min(1).optional().nullable()
						})
						.optional()
				})
				.optional()
			// Note: curve_data is computed by the backend and should not be sent from frontend
		})
		.optional(),
	// .default({
	// 	points: { point1: { probability: 0.99, acceptable_loss: 1 }, point2: { probability: 0.01 } }
	// }),
	loss_threshold: z.number().optional().nullable(),
	eta: z.union([z.literal('').transform(() => null), z.iso.date()]).nullish(),
	due_date: z.union([z.literal('').transform(() => null), z.iso.date()]).nullish(),
	folder: z.string()
});

export const quantitativeRiskScenarioSchema = z.object({
	...NameDescriptionMixin,
	quantitative_risk_study: z.string().uuid(),
	assets: z.string().uuid().optional().array().optional(),
	owner: z.string().uuid().optional().array().optional(),
	priority: z.number().optional().nullable(),
	status: z.string().optional().default('draft'),
	vulnerabilities: z.string().uuid().optional().array().optional(),
	threats: z.string().uuid().optional().array().optional(),
	threat_models: z
		.preprocess(
			(value) =>
				value === undefined || value === null || value === ''
					? []
					: Array.isArray(value)
						? value.filter(Boolean)
						: [value],
			z.string().uuid().array()
		)
		.optional(),
	qualifications: z.string().uuid().optional().array().optional(),
	observation: z.string().optional().nullable(),
	is_selected: z.boolean().default(true),
	ref_id: z.string().optional()
});

export const quantitativeRiskHypothesisSchema = z.object({
	...NameDescriptionMixin,
	quantitative_risk_scenario: z.string().uuid(),
	existing_applied_controls: z.string().uuid().optional().array().optional(),
	added_applied_controls: z.string().uuid().optional().array().optional(),
	removed_applied_controls: z.string().uuid().optional().array().optional(),
	risk_stage: z.string().optional().default('residual'),
	ref_id: z.string().optional(),
	is_selected: z.boolean().default(true),
	probability: z.coerce.number().min(0).max(1).optional(),
	impact: z
		.object({
			distribution: z.string().default('LOGNORMAL-CI90'),
			lb: z.coerce.number().min(0).optional(),
			ub: z.coerce.number().min(0).optional()
		})
		.optional(),
	observation: z.string().optional().nullable(),
	filtering_labels: z.string().optional().array().optional()
});
export const ebiosRMSchema = z.object({
	filtering_labels: z.string().optional().array().optional(),
	...NameDescriptionMixin,
	genericcollection: z.preprocess(toArrayPreprocessor, z.array(z.string().optional())).optional(),
	version: z.string().optional().default('0.1'),
	quotation_method: z.string().optional().default('express'),
	status: z.string().optional().default('planned'),
	ref_id: z.string().optional().default(''),
	risk_matrix: z.string(),
	authors: z.array(z.string().optional()).optional(),
	reviewers: z.array(z.string().optional()).optional(),
	observation: z.string().optional().nullable(),
	assets: z.string().uuid().optional().array().optional(),
	folder: z.string(),
	compliance_assessments: z.string().uuid().optional().array().optional(),
	reference_entity: z.string().optional(),
	classification: z.string().uuid().optional().nullable(),
	objectives: z.string().optional(),
	constraints_hypotheses: z.string().optional(),
	responsibility_matrix: z.string().optional().nullable(),
	eta: z.union([z.literal('').transform(() => null), z.iso.date()]).nullish(),
	due_date: z.union([z.literal('').transform(() => null), z.iso.date()]).nullish()
});

// the user picks the destination domain (folder); it defaults to the source's
export const ebiosRMDuplicateSchema = z.object({
	...NameDescriptionMixin,
	ref_id: z.string().optional(),
	version: z.string().optional(),
	folder: z.string().optional()
});

export const fearedEventsSchema = z.object({
	...NameDescriptionMixin,
	ref_id: z.string().optional(),
	gravity: z.number().optional().default(-1),
	is_selected: z.boolean().default(true),
	justification: z.string().optional(),
	ebios_rm_study: z.string(),
	folder: z.string(),
	assets: z.string().uuid().optional().array().optional(),
	qualifications: z.string().uuid().optional().array().optional()
});

export const roToSchema = z.object({
	ebios_rm_study: z.string(),
	folder: z.string(),
	feared_events: z.string().uuid().optional().array().optional(),
	risk_origin: z.string(),
	target_objective: z.string(),
	target_objective_category: z.string().uuid().optional().nullable(),
	motivation: z.number().default(0).optional(),
	resources: z.number().default(0).optional(),
	activity: z.number().min(0).max(4).optional().default(0),
	is_selected: z.boolean().default(true),
	justification: z.string().optional()
});

export const StakeholderSchema = z.object({
	ebios_rm_study: z.string(),
	applied_controls: z.string().uuid().optional().array().optional(),
	category: z.string(),
	entity: z.string(),
	current_dependency: z.number().min(0).max(4).default(0).optional(),
	current_penetration: z.number().min(0).max(4).default(0).optional(),
	current_maturity: z.number().min(1).max(4).default(1).optional(),
	current_trust: z.number().min(1).max(4).default(1).optional(),
	current_criticality: z.number().min(0).max(16).default(0).optional(),
	residual_dependency: z.number().min(0).max(4).default(0).optional(),
	residual_penetration: z.number().min(0).max(4).default(0).optional(),
	residual_maturity: z.number().min(1).max(4).default(1).optional(),
	residual_trust: z.number().min(1).max(4).default(1).optional(),
	residual_criticality: z.number().min(0).max(16).default(0).optional(),
	is_selected: z.boolean().default(true),
	justification: z.string().optional(),
	folder: z.string()
});

export const StrategicScenarioSchema = z.object({
	...NameDescriptionMixin,
	ebios_rm_study: z.string(),
	ro_to_couple: z.string().uuid(),
	focused_feared_event: z.string().uuid().nullable().optional(),
	gravity_forced: z.number().int().nullable().optional(),
	ref_id: z.string().optional(),
	folder: z.string()
});

export const AttackPathSchema = z.object({
	...NameDescriptionMixin,
	ref_id: z.string().optional(),
	ebios_rm_study: z.string(),
	strategic_scenario: z.string().uuid(),
	stakeholders: z.string().uuid().optional().array().optional(),
	is_selected: z.boolean().default(true),
	justification: z.string().optional(),
	folder: z.string()
});

export const operationalScenarioSchema = z.object({
	ebios_rm_study: z.string(),
	attack_path: z.string().uuid(),
	threats: z.string().uuid().optional().array().optional(),
	techniques: z.string().uuid().optional().array().optional(),
	operating_modes_description: z.string().optional(),
	likelihood: z.number().optional().default(-1),
	likelihood_forced: z.number().int().nullable().optional(),
	is_selected: z.boolean().default(true),
	justification: z.string().optional(),
	folder: z.string(),
	strategic_scenario: z.string().optional()
});

export const SecurityExceptionSchema = z.object({
	...NameDescriptionMixin,
	genericcollection: z.preprocess(toArrayPreprocessor, z.array(z.string().optional())).optional(),
	folder: z.string(),
	ref_id: z.string().optional(),
	owners: z.array(z.string().optional()).optional(),
	approver: z.string().optional().nullable(),
	severity: z.number().default(-1).optional(),
	status: z.string().default('draft'),
	expiration_date: z.union([z.literal('').transform(() => null), z.iso.date()]).nullish(),
	requirement_assessments: z.string().optional().array().optional(),
	applied_controls: z.string().uuid().optional().array().optional(),
	assets: z.string().uuid().optional().array().optional(),
	vulnerabilities: z.string().uuid().optional().array().optional(),
	evidences: z.string().uuid().optional().array().optional(),
	observation: z.string().optional().nullable(),
	link: z.string().url().optional().nullable().or(z.literal('')),
	custom_fields: z.record(z.string(), z.any()).optional()
});

export const QuickFormPublicationSchema = z.object({
	...NameDescriptionMixin,
	folder: z.string(),
	quick_form: z.string(),
	submission_folder: z.string().optional().nullable(),
	enabled: z.boolean().default(true).optional(),
	audience_groups: z.array(z.string().optional()).optional(),
	default_reviewers: z.array(z.string().optional()).optional(),
	allow_multiple_drafts: z.boolean().default(false).optional(),
	icon: z.string().optional(),
	order: z.number().default(0).optional(),
	show_projection: z.boolean().default(false).optional(),
	always_review: z.boolean().default(false).optional()
});

export const QuickFormResponseSchema = z.object({
	...NameDescriptionMixin,
	folder: z.string(),
	quick_form: z.string(),
	respondents: z.array(z.string().optional()).optional(),
	reviewers: z.array(z.string().optional()).optional(),
	eta: z.union([z.literal('').transform(() => null), z.iso.date()]).nullish(),
	due_date: z.union([z.literal('').transform(() => null), z.iso.date()]).nullish(),
	observation: z.string().optional().nullable(),
	start_now: z.boolean().default(false).optional()
});

export const FindingSchema = z.object({
	...NameDescriptionMixin,
	ref_id: z.string().optional(),
	owner: z.string().optional().array().optional(),
	status: z.string().default('--'),
	threats: z.string().uuid().optional().array().optional(),
	vulnerabilities: z.string().uuid().optional().array().optional(),
	applied_controls: z.string().uuid().optional().array().optional(),
	reference_controls: z.string().uuid().optional().array().optional(),
	task_templates: z.string().uuid().optional().array().optional(),
	findings_assessment: z.string().optional().nullable(),
	requirement_node: z.string().uuid().optional().nullable(),
	requirement_assessment: z.string().uuid().optional().nullable(),
	folder: z.string().optional(),
	asset: z.string().optional().nullable(),
	severity: z.number().default(-1),
	priority: z.number().optional().nullable(),
	filtering_labels: z.string().optional().array().optional(),
	evidences: z.string().uuid().optional().array().optional(),
	eta: z.union([z.literal('').transform(() => null), z.iso.date()]).nullish(),
	due_date: z.union([z.literal('').transform(() => null), z.iso.date()]).nullish(),
	observation: z.string().optional().nullable(),
	recommendation: z.string().optional().nullable()
});

export const FindingsAssessmentSchema = z.object({
	...NameDescriptionMixin,
	genericcollection: z.preprocess(toArrayPreprocessor, z.array(z.string().optional())).optional(),
	version: z.string().optional().default('0.1'),
	folder: z.string(),
	perimeter: z.string().optional().nullable(),
	status: z.string().optional().nullable(),
	ref_id: z.string().optional(),
	eta: z.union([z.literal('').transform(() => null), z.iso.date()]).nullish(),
	due_date: z.union([z.literal('').transform(() => null), z.iso.date()]).nullish(),
	authors: z.array(z.string().optional()).optional(),
	reviewers: z.array(z.string().optional()).optional(),
	observation: z.string().optional().nullable(),
	category: z.string().default('--'),
	evidences: z.string().uuid().optional().array().optional(),
	filtering_labels: z.string().optional().array().optional(),
	reported_at: z.union([z.literal('').transform(() => null), z.iso.date()]).nullish(),
	start_date: z.union([z.literal('').transform(() => null), z.iso.date()]).nullish(),
	objectives: z.string().optional().nullable(),
	budget: z.coerce.number().optional().nullable(),
	expenses: z.coerce.number().optional().nullable(),
	reference_link: z.string().url().optional().nullable().or(z.literal('')),
	is_locked: z.boolean().optional().default(false)
});

export const PostureAssessmentSchema = z.object({
	...NameDescriptionMixin,
	ref_id: z.string().optional(),
	folder: z.string(),
	perimeter: z.string().optional().nullable(),
	status: z.string().optional().nullable(),
	framework: z.string(),
	selected_implementation_groups: z.array(z.string().optional()).optional(),
	history_depth: z.number().int().min(1).optional().default(10),
	authors: z.array(z.string().optional()).optional(),
	observation: z.string().optional().nullable(),
	follow_up_assessment: z.string().optional().nullable(),
	create_follow_up_assessment: z.boolean().optional().default(true)
});

export const IncidentSchema = z.object({
	...NameDescriptionMixin,
	folder: z.string(),
	reported_at: z
		.string()
		.datetime({ local: true })
		.refine((val) => !val || new Date(val) <= new Date(), {
			message: m.timestampCannotBeInTheFuture()
		})
		.optional(),
	ref_id: z.string().optional(),
	status: z.string().default('new'),
	detection: z.string().default('internally_detected'),
	severity: z.number().default(6),
	link: z
		.string()
		.refine((val) => val === '' || (val.startsWith('http') && URL.canParse(val)), {
			message: "Link must be either empty or a valid URL starting with 'http'"
		})
		.optional(),
	threats: z.string().uuid().optional().array().optional(),
	owners: z.string().uuid().optional().array().optional(),
	assets: z.string().uuid().optional().array().optional(),
	vulnerabilities: z.string().uuid().optional().array().optional(),
	qualifications: z.string().uuid().optional().array().optional(),
	filtering_labels: z.string().optional().array().optional(),
	entities: z.string().uuid().optional().array().optional(),
	applied_controls: z.string().uuid().optional().array().optional(),
	task_templates: z.string().uuid().optional().array().optional(),
	occurred_at: z
		.string()
		.datetime({ local: true })
		.refine((val) => !val || new Date(val) <= new Date(), {
			message: m.timestampCannotBeInTheFuture()
		})
		.optional(),
	resolved_at: z
		.string()
		.datetime({ local: true })
		.refine((val) => !val || new Date(val) <= new Date(), {
			message: m.timestampCannotBeInTheFuture()
		})
		.optional(),
	resolution: z.string().optional().default(''),
	is_bcp_activated: z.boolean().optional().nullable(),
	root_cause: z.string().optional().nullable(),
	nis2_significant: z.boolean().optional().nullable(),
	nis2_malicious_intent: z.string().optional().nullable(),
	nis2_cross_border_impact: z.string().optional().nullable(),
	nis2_early_warning_at: z.string().datetime({ local: true }).optional().nullable(),
	nis2_notification_at: z.string().datetime({ local: true }).optional().nullable(),
	nis2_final_report_at: z.string().datetime({ local: true }).optional().nullable(),
	nis2_reference: z.string().max(255).optional().default('')
});

export const DoraIncidentReportSchema = z.object({
	incident: z.string(),
	incident_submission: z.string(),
	report_currency: z.string().optional().default(''),
	folder: z.string(),
	submitting_entity: z.string().optional().nullable(),
	ultimate_parent_entity: z.string().optional().nullable(),
	affected_entities: z.string().uuid().optional().array().optional(),
	primary_contact_name: z.string().optional().default(''),
	primary_contact_email: z.string().optional().default(''),
	primary_contact_phone: z.string().optional().default(''),
	secondary_contact_name: z.string().optional().default(''),
	secondary_contact_email: z.string().optional().default(''),
	secondary_contact_phone: z.string().optional().default(''),
	financial_entity_code: z.string().optional().default(''),
	detection_date_time: z.string().datetime({ local: true }).optional().nullable(),
	classification_date_time: z.string().datetime({ local: true }).optional().nullable(),
	incident_description: z.string().optional().default(''),
	other_information: z.string().optional().default(''),
	incident_duration: z.string().optional().default(''),
	originates_from_third_party_provider: z.string().optional().default(''),
	incident_discovery: z.string().optional().default(''),
	competent_authority_code: z.string().optional().default(''),
	classification_types: z.any().optional(),
	incident_type: z.any().optional(),
	root_cause_hl_classification: z.any().optional(),
	root_causes_detailed_classification: z.any().optional(),
	root_causes_additional_classification: z.any().optional(),
	root_causes_other: z.string().optional().default(''),
	root_causes_information: z.string().optional().default(''),
	root_cause_addressing_date_time: z.string().datetime({ local: true }).optional().nullable(),
	incident_resolution_vs_planned: z.string().optional().default(''),
	assessment_of_risk_to_critical_functions: z.string().optional().default(''),
	information_relevant_to_resolution_authorities: z.string().optional().default(''),
	financial_recoveries_amount: z.number().optional().nullable(),
	gross_amount_indirect_direct_costs: z.number().optional().nullable(),
	recurring_non_major_incidents_description: z.string().optional().default(''),
	recurring_incident_date: z.string().datetime({ local: true }).optional().nullable(),
	impact_assessment: z.any().optional(),
	reporting_to_other_authorities: z.any().optional(),
	reporting_to_other_authorities_other: z.string().optional().default(''),
	info_duration_service_downtime_actual_or_estimate: z.string().optional().default(''),
	is_submitted: z.boolean().optional().default(false)
});

export const TimelineEntrySchema = z.object({
	folder: z.string(),
	incident: z.string(),
	entry: z.string(),
	entry_type: z.string().default('observation'),
	timestamp: z
		.string()
		.datetime({ local: true })
		.refine((val) => !val || new Date(val) <= new Date(), {
			message: m.timestampCannotBeInTheFuture()
		}),
	observation: z.string().optional().nullable(),
	evidences: z.string().uuid().optional().array().optional()
});

export const TaskTemplateSchema = z.object({
	...NameDescriptionMixin,
	commitment_state: z.string().optional(),
	commitment_notes: z.string().optional().nullable(),
	folder: z.string(),
	status: z.string().default('pending'),
	assigned_to: z.string().optional().array().optional(),
	ref_id: z.string().optional(),
	task_date: z
		.string()
		.default(() => {
			const date = new Date();
			const year = date.getFullYear();
			const month = String(date.getMonth() + 1).padStart(2, '0'); // Months are zero-based
			const day = String(date.getDate()).padStart(2, '0');
			return `${year}-${month}-${day}`;
		})
		.optional(),
	is_recurrent: z.boolean().optional(),
	enabled: z.boolean().default(true).optional(),
	assets: z.string().uuid().optional().array().optional(),
	applied_controls: z.preprocess(toArrayPreprocessor, z.array(z.string().optional())).optional(),
	compliance_assessments: z.string().uuid().optional().array().optional(),
	risk_assessments: z.string().uuid().optional().array().optional(),
	findings_assessment: z.string().uuid().optional().array().optional(),
	findings: z.string().uuid().optional().array().optional(),
	vulnerabilities: z.string().uuid().optional().array().optional(),
	requirement_assessments: z.string().uuid().optional().array().optional(),
	objectives: z.string().uuid().optional().array().optional(),
	incidents: z.string().uuid().optional().array().optional(),
	observation: z.string().optional(),
	filtering_labels: z.string().optional().array().optional(),
	evidences: z.union([z.string().uuid(), z.string()]).optional().array().optional(), // Allow both UUIDs and strings for evidences created from the form
	schedule: z
		.object({
			interval: z.number().min(1).positive().optional(),
			frequency: z.string().optional(),
			weeks_of_month: z.number().min(-1).max(4).array().optional(),
			days_of_week: z.number().min(1).max(7).array().optional(),
			months_of_year: z.number().min(1).max(12).array().optional(),
			end_date: z.union([z.literal('').transform(() => undefined), z.string().optional()])
		})
		.default({
			interval: 1,
			frequency: 'DAILY'
		})
		.optional()
		// Add cross-field validation for weeks_of_month and days_of_week (only for MONTHLY/YEARLY)
		.refine(
			(schedule) => {
				if (!schedule) return true;

				// Only apply this validation for MONTHLY and YEARLY frequencies
				if (schedule.frequency !== 'MONTHLY' && schedule.frequency !== 'YEARLY') {
					return true;
				}

				const hasWeeksOfMonth = schedule.weeks_of_month && schedule.weeks_of_month.length > 0;
				const hasDaysOfWeek = schedule.days_of_week && schedule.days_of_week.length > 0;

				// If weeks_of_month is provided, days_of_week must also be provided
				return !hasWeeksOfMonth || hasDaysOfWeek;
			},
			{
				message: m.daysOfWeekErrorMessage(),
				path: ['days_of_week']
			}
		)
		.refine(
			(schedule) => {
				if (!schedule) return true;

				// Only apply this validation for MONTHLY and YEARLY frequencies
				if (schedule.frequency !== 'MONTHLY' && schedule.frequency !== 'YEARLY') {
					return true;
				}

				const hasWeeksOfMonth = schedule.weeks_of_month && schedule.weeks_of_month.length > 0;
				const hasDaysOfWeek = schedule.days_of_week && schedule.days_of_week.length > 0;

				// If days_of_week is provided, weeks_of_month must also be provided
				return !hasDaysOfWeek || hasWeeksOfMonth;
			},
			{
				message: m.weeksOfMonthErrorMessage(),
				path: ['weeks_of_month']
			}
		),
	link: z
		.string()
		.refine((val) => val === '' || (val.startsWith('http') && URL.canParse(val)), {
			message: 'Invalid URL format'
		})
		.optional()
});

export const TaskNodeSchema = z.object({
	due_date: z.string().optional(),
	status: z.string().optional(),
	observation: z.string().optional(),
	evidences: z.string().uuid().optional().array().optional()
});

export const AuthTokenCreateSchema = z.object({
	name: z.string().min(1).max(255),
	expiry: z.number().positive().min(1).max(365).default(30).optional()
});

export const ElementaryActionSchema = z.object({
	...NameDescriptionMixin,
	folder: z.string(),
	ref_id: z.string().optional(),
	threat: z.string().uuid().optional().nullable(),
	technique: z.string().uuid().optional().nullable(),
	icon: z.string().optional().nullable(),
	attack_stage: z.number().default(0),
	operating_modes: z.string().uuid().optional().array().optional()
});

export const OperatingModeSchema = z.object({
	...NameDescriptionMixin,
	operational_scenario: z.string().uuid(),
	ref_id: z.string().optional(),
	likelihood: z.number().optional().default(-1),
	folder: z.string()
});

export const KillChainSchema = z.object({
	operating_mode: z.string().uuid(),
	elementary_action: z.string().uuid(),
	// is_highlighted: z.boolean().default(false),
	antecedents: z.string().uuid().optional().array().optional(),
	logic_operator: z.string().optional().nullable(),
	assets: z.string().uuid().optional().array().optional(),
	folder: z.string()
});

export const CustomFieldDefinitionSchema = z
	.object({
		model: z.string().optional(),
		key: z
			.string()
			.min(1)
			.regex(/^[a-z0-9_]+$/, {
				message: 'Use lowercase letters, digits and underscores only.'
			}),
		label: z.string().min(1),
		help_text: z.string().optional().default(''),
		field_type: z.enum(['text', 'number', 'date', 'boolean', 'choice', 'multi_choice', 'url']),
		required: z.boolean().default(false),
		visible: z.boolean().default(true),
		searchable: z.boolean().default(false),
		filterable: z.boolean().default(true),
		order: z.number().default(0),
		folder: z.string(),
		choices: z
			.array(
				z.object({
					value: z.string().min(1),
					label: z.string().min(1),
					order: z.number().default(0),
					translations: z.record(z.string(), z.any()).optional()
				})
			)
			.optional()
			.default([]),
		translations: z.record(z.string(), z.any()).optional()
	})
	.superRefine((data, ctx) => {
		if (
			(data.field_type === 'choice' || data.field_type === 'multi_choice') &&
			data.choices.length === 0
		) {
			ctx.addIssue({
				code: 'custom',
				path: ['choices'],
				message: 'At least one choice is required for choice fields.'
			});
		}
	});

export const TerminologySchema = z.object({
	...NameDescriptionMixin,
	field_path: z.string().min(1),
	is_visible: z.boolean().default(true),
	// Builtin values store {name: ...} per language
	translations: z.record(
		z.string().min(1),
		z.union([z.string().min(1), z.record(z.string(), z.string())])
	)
});

export const ObjectClassificationSchema = z.object({
	...NameDescriptionMixin,
	ref_id: z.string().optional().default(''),
	is_visible: z.boolean().default(true),
	translations: z.record(z.string().min(1), z.any()).optional()
});

export const ClassificationLevelSchema = z.object({
	...NameDescriptionMixin,
	object_classification: z.string(),
	rank: z.number().int().min(0).default(0),
	abbreviation: z.string().optional().default(''),
	hexcolor: z.string().optional().default(''),
	is_visible: z.boolean().default(true),
	translations: z.record(z.string().min(1), z.any()).optional()
});

export const AssetClassSchema = z.object({
	...NameDescriptionMixin,
	parent: z.string().optional().nullable(),
	is_visible: z.boolean().default(true),
	// {locale: {name, description}}
	translations: z.record(z.string().min(1), z.record(z.string().min(1), z.string())).optional()
});

export const RoleSchema = z.object({
	...NameDescriptionMixin,
	permissions: z.array(z.number()).optional()
});

// PMBOK
export const GenericCollectionSchema = z.object({
	...NameDescriptionMixin,
	folder: z.string(),
	ref_id: z.string().optional(),
	compliance_assessments: z.array(z.string().uuid().optional()).optional(),
	risk_assessments: z.array(z.string().uuid().optional()).optional(),
	crq_studies: z.array(z.string().uuid().optional()).optional(),
	ebios_studies: z.array(z.string().uuid().optional()).optional(),
	entity_assessments: z.array(z.string().uuid().optional()).optional(),
	findings_assessments: z.array(z.string().uuid().optional()).optional(),
	documents: z.array(z.string().uuid().optional()).optional(),
	security_exceptions: z.array(z.string().uuid().optional()).optional(),
	policies: z.array(z.string().uuid().optional()).optional(),
	applied_controls: z.array(z.string().uuid().optional()).optional(),
	document_containers: z.array(z.string().uuid().optional()).optional(),
	business_impact_analyses: z.array(z.string().uuid().optional()).optional(),
	dependencies: z.array(z.string().uuid().optional()).optional(),
	observation: z.string().optional().nullable(),
	filtering_labels: z.array(z.string().uuid().optional()).optional()
});

export const AccreditationSchema = z.object({
	...NameDescriptionMixin,
	folder: z.string(),
	ref_id: z.string().optional(),
	category: z.string().uuid(),
	authority: z.string().uuid().optional().nullable(),
	authority_name: z.string().optional(),
	status: z.string().uuid(),
	author: z.string().uuid().optional().nullable(),
	commission_date: z.union([z.literal('').transform(() => null), z.iso.date()]).nullish(),
	duration_months: z.coerce.number().int().min(1).optional().nullable(),
	expiry_date: z.union([z.literal('').transform(() => null), z.iso.date()]).nullish(),
	linked_collection: z.string().uuid().optional().nullable(),
	checklist: z.string().uuid().optional().nullable(),
	asset: z.string().uuid().optional().nullable(),
	decision_evidence: z.array(z.string().uuid().optional()).optional(),
	observation: z.string().optional().nullable(),
	filtering_labels: z.array(z.string().uuid().optional()).optional()
});

export const ProjectSchema = z.object({
	...NameDescriptionMixin,
	folder: z.string(),
	kind: z.enum(['portfolio', 'program', 'project']).default('project'),
	ref_id: z.string().optional(),
	ref_link: z.string().url().optional().or(z.literal('')),
	owner: z.string().uuid().optional().nullable(),
	sponsor: z.string().uuid().optional().nullable(),
	status: z.string().uuid().optional().nullable(),
	priority: z.coerce.number().int().min(1).max(4).optional().nullable(),
	health: z.string().uuid().optional().nullable(),
	start_date: z.union([z.literal('').transform(() => null), z.iso.date()]).nullish(),
	end_date: z.union([z.literal('').transform(() => null), z.iso.date()]).nullish(),
	eta: z.union([z.literal('').transform(() => null), z.iso.date()]).nullish(),
	closed_at: z.union([z.literal('').transform(() => null), z.iso.date()]).nullish(),
	progress: z.coerce.number().int().min(0).max(100).optional().nullable(),
	purpose: z.string().optional(),
	objectives: z.string().optional(),
	success_criteria: z.string().optional(),
	business_case: z.string().optional(),
	deliverables: z.string().optional(),
	assumptions: z.string().optional(),
	constraints: z.string().optional(),
	dependencies_note: z.string().optional(),
	exit_criteria: z.string().optional(),
	organizational_alignment: z.string().optional(),
	approval_requirements: z.string().optional(),
	budget: z.coerce.number().optional().nullable(),
	actual_cost: z.coerce.number().optional().nullable(),
	currency: z.string().max(3).optional(),
	linked_collection: z.string().uuid().optional().nullable(),
	create_collection: z.boolean().optional().default(true),
	parent_project: z.string().uuid().optional().nullable(),
	main_asset: z.string().uuid().optional().nullable(),
	tolerances: z.record(z.string(), z.unknown()).optional(),
	observation: z.string().optional().nullable(),
	filtering_labels: z.array(z.string().uuid().optional()).optional(),
	custom_fields: z.record(z.string(), z.any()).optional()
});

export const ResponsibilityRoleSchema = z.object({
	...NameDescriptionMixin,
	folder: z.string(),
	code: z.string().min(1).max(8),
	color: z.string().optional(),
	order: z.coerce.number().int().min(0).default(0),
	taxonomy: z.string().default('custom'),
	is_visible: z.boolean().default(true),
	builtin: z.boolean().default(false)
});

export const ResponsibilityMatrixSchema = z.object({
	...NameDescriptionMixin,
	folder: z.string(),
	ref_id: z.string().optional(),
	preset: z.enum(['raci', 'rasci', 'rapid', 'custom']).default('raci'),
	roles: z.array(z.string().uuid().optional()).optional(),
	filtering_labels: z.array(z.string().uuid().optional()).optional()
});

export const ResponsibilityMatrixActivitySchema = z.object({
	name: z.string().min(1).max(500),
	description: z.string().optional(),
	order: z.coerce.number().int().min(0).default(0),
	matrix: z.string().uuid()
});

export const ResponsibilityMatrixActorSchema = z.object({
	matrix: z.string().uuid(),
	actor: z.string().uuid(),
	order: z.coerce.number().int().min(0).default(0)
});

export const ResponsibilityAssignmentSchema = z.object({
	activity: z.string().uuid(),
	actor: z.string().uuid(),
	role: z.string().uuid()
});

export const WorkflowSchema = z.object({
	...NameDescriptionMixin,
	folder: z.string(),
	ref_id: z.string().optional(),
	filtering_labels: z.array(z.string().uuid()).optional()
});

// Metrology
export const MetricDefinitionSchema = z.object({
	...NameDescriptionMixin,
	folder: z.string(),
	ref_id: z.string().optional(),
	category: z.string().default('quantitative'),
	unit: z.string().optional().nullable(),
	choices_definition: jsonSchema.optional().nullable(),
	provider: z.string().optional().nullable(),
	higher_is_better: z.boolean().nullable().default(null),
	decimals: z.coerce.number().int().min(0).max(6).optional().nullable(),
	default_target: z.number().optional().nullable(),
	default_collection_frequency: z.string().max(20).optional().nullable(),
	datasets: jsonSchema.optional().nullable(),
	inputs: jsonSchema.optional().nullable(),
	expression: z.string().optional(),
	filtering_labels: z.string().optional().array().optional()
});

// A metric made in one step: the definition's fields, created with it.
export const InlineMetricDefinitionSchema = z.object({
	category: z.string().default('quantitative'),
	unit: z.string().optional().nullable(),
	choices_definition: jsonSchema.optional().nullable(),
	higher_is_better: z.boolean().nullable().default(null),
	decimals: z.coerce.number().int().min(0).max(6).optional().nullable(),
	default_target: z.coerce.number().optional().nullable(),
	default_collection_frequency: z.string().max(20).optional().nullable()
});

export const MetricInstanceSchema = z.object({
	...NameDescriptionMixin,
	folder: z.string(),
	ref_id: z.string().optional(),
	metric_definition: z.string().uuid().optional().nullable(),
	definition: InlineMetricDefinitionSchema.optional().nullable(),
	collection_grace_days: z.coerce.number().int().min(0).max(28).optional().nullable(),
	status: z.string().default('draft'),
	owner: z.array(z.string().uuid().optional()).optional(),
	target_value: z.coerce.number().optional().nullable(),
	collection_frequency: z.string().optional().nullable(),
	organisation_objectives: z.string().uuid().optional().array().optional(),
	applied_controls: z.preprocess(toArrayPreprocessor, z.array(z.string().optional())).optional(),
	filtering_labels: z.string().optional().array().optional(),
	evidences: z.string().uuid().optional().nullable(),
	input_choices: jsonSchema.optional().nullable()
});

export const CustomMetricSampleSchema = z.object({
	metric_instance: z.string().uuid(),
	period_start: z.string().optional().nullable(),
	timestamp: z.iso.datetime(),
	value: jsonSchema,
	observation: z.string().optional().nullable(),
	evidence_revision: z.string().uuid().optional().nullable()
});

export const DashboardSchema = z.object({
	...NameDescriptionMixin,
	folder: z.string(),
	ref_id: z.string().optional(),
	dashboard_definition: jsonSchema.default({}),
	filtering_labels: z.string().optional().array().optional()
});

export const DashboardWidgetSchema = z.object({
	folder: z.string(),
	dashboard: z.string().uuid(),
	// Custom metric (optional - either this or builtin fields)
	metric_instance: z.string().uuid().optional().nullable(),
	// Builtin metric fields (optional - either this or metric_instance)
	target_model: z.string().optional().nullable(),
	target_object_id: z.string().uuid().optional().nullable(),
	metric_key: z.string().optional().nullable(),
	// Text widget content (for chart_type='text')
	text_content: z.string().optional().nullable(),
	// Common fields
	title: z.string().optional().nullable(),
	position_x: z.coerce.number().min(0).max(11).default(0),
	position_y: z.coerce.number().min(0).default(0),
	width: z.coerce.number().min(1).max(12).default(6),
	height: z.coerce.number().min(1).default(2),
	chart_type: z.string().default('kpi_card'),
	time_range: z.string().default('last_30_days'),
	aggregation: z.string().default('none'),
	show_target: z.boolean().default(true),
	show_legend: z.boolean().default(true),
	widget_config: jsonSchema.default({})
});

export const teamSchema = z.object({
	...NameDescriptionMixin,
	team_email: z.string().email().optional(),
	folder: z.string(),
	members: z.array(z.string().uuid().optional()).optional(),
	leader: z.string().uuid().optional().nullable(),
	deputies: z.array(z.string().uuid().optional()).optional(),
	user_groups: z.array(z.string().uuid().optional()).optional()
});

export const DocumentContainerSchema = z.object({
	genericcollection: z.preprocess(toArrayPreprocessor, z.array(z.string().optional())).optional(),
	ref_id: z.string().max(100).optional().default(''),
	name: z.string().max(200).optional().default(''),
	description: z.string().optional().default(''),
	document_type: z.string().optional().default('policy'),
	folder: z.string(),
	classification: z.string().uuid().optional().nullable(),
	policies: z.array(z.string().uuid()).optional().default([]),
	applied_controls: z.array(z.string().uuid()).optional().default([]),
	task_templates: z.array(z.string().uuid()).optional().default([]),
	processings: z.array(z.string().uuid()).optional().default([]),
	assets: z.array(z.string().uuid()).optional().default([]),
	reviewers: z.array(z.string().uuid()).optional().default([]),
	filtering_labels: z.array(z.string()).optional().default([])
});

export const DocumentTemplateSchema = z.object({
	ref_id: z.string().max(100),
	name: z.string().max(200),
	description: z.string().optional().default(''),
	provider: z.string().max(200).optional().default(''),
	document_type: z.string().optional().default('policy'),
	content: z.string().optional().default(''),
	locale: z.string().optional().default('en'),
	folder: z.string()
});

export const ManagedDocumentSchema = z.object({
	name: z.string().max(200).optional().default(''),
	description: z.string().optional().default(''),
	document_type: z.string().optional().default('policy'),
	policy: z.string().uuid().optional().nullable(),
	folder: z.string(),
	template_used: z.string().optional().nullable(),
	initial_version: z.number().int().min(1).max(9999).optional()
});

export const DocumentRevisionSchema = z.object({
	document: z.string().uuid(),
	folder: z.string(),
	version_number: z.number().optional(),
	content: z.string().optional().default(''),
	status: z.string().optional().default('draft'),
	change_summary: z.string().optional().default(''),
	reviewer_comments: z.string().optional().nullable()
});

export const IdPGroupSchema = z.object({
	id: z.string().uuid().optional(),
	name: z.string().min(1),
	user_groups: z.array(z.string().uuid().optional()).optional()
});

export const IdentityProviderSchema = z.object({
	name: z.string().min(1).max(40),
	provider_id: z
		.string()
		.min(1)
		.max(200)
		.regex(/^[a-z0-9]+(?:-[a-z0-9]+)*$/),
	client_id: z.string().min(1).max(191),
	server_url: z.string().url().max(1024)
});

export const ServiceAccountSchema = z
	.object({
		name: z.string().min(1).max(100),
		description: z.string().optional().nullable(),
		authorization_mode: z.enum(['role', 'custom', 'global_admin']).default('custom'),
		identity_source: z.enum(['local', 'federated']).default('local'),
		social_app: z.coerce.number().int().positive().optional().nullable(),
		federated_subject: z.string().max(255).optional().nullable(),
		permissions: z.array(z.number()).optional(),
		role: z.string().uuid().optional().nullable(),
		folders: z.array(z.string().uuid()).min(1),
		is_recursive: z.boolean().default(true),
		expiry_date: z.union([z.literal('').transform(() => null), z.iso.date()]).nullish()
	})
	// Mirrors the backend check: both are required together for a federated account.
	// A blank input reaches us as null (superforms nullifies empty strings), so a
	// per-field min(1) would never fire.
	.superRefine((data, ctx) => {
		if (data.identity_source !== 'federated') return;
		if (data.social_app == null) {
			ctx.addIssue({ code: 'custom', path: ['social_app'], message: 'socialAppRequired' });
		}
		if (!data.federated_subject) {
			ctx.addIssue({
				code: 'custom',
				path: ['federated_subject'],
				message: 'federatedSubjectRequired'
			});
		}
	});

const SCHEMA_MAP: Record<string, ZodSchema> = {
	folders: FolderSchema,
	'folders-import': FolderImportSchema,
	perimeters: PerimeterSchema,
	'risk-matrices': RiskMatrixSchema,
	'risk-assessments': RiskAssessmentSchema,
	threats: ThreatSchema,
	'ttp-catalogs': TTPCatalogSchema,
	tactics: TacticSchema,
	techniques: TechniqueSchema,
	'threat-models': ThreatModelSchema,
	'security-advisories': SecurityAdvisorySchema,
	cwes: CWESchema,
	'risk-scenarios': RiskScenarioSchema,
	'applied-controls': AppliedControlSchema,
	'applied-controls_duplicate': AppliedControlDuplicateSchema,
	'organisation-objectives_duplicate': OrganisationObjectiveDuplicateSchema,
	policies: PolicySchema,
	'risk-acceptances': RiskAcceptanceSchema,
	'validation-flows': ValidationFlowSchema,
	'reference-controls': ReferenceControlSchema,
	assets: AssetSchema,
	'requirement-assessments': RequirementAssessmentSchema,
	'compliance-assessments': ComplianceAssessmentSchema,
	campaigns: CampaignSchema,
	evidences: EvidenceSchema,
	'evidence-revisions': EvidenceRevisionSchema,
	users: UserCreateSchema,
	'idp-groups': IdPGroupSchema,
	'identity-providers': IdentityProviderSchema,
	'service-accounts': ServiceAccountSchema,
	'sso-settings': SSOSettingsSchema,
	'general-settings': GeneralSettingsSchema,
	'feature-flags': FeatureFlagsSchema,
	'vulnerability-sla': VulnerabilitySlaSchema,
	'sec-intel-feeds': SecIntelFeedsSchema,
	entities: EntitiesSchema,
	'entity-assessments': EntityAssessmentSchema,
	representatives: representativeSchema,
	'entity-scores': entityScoreSchema,
	tiers: tierSchema,
	solutions: solutionSchema,
	contracts: contractSchema,
	vulnerabilities: vulnerabilitySchema,
	'filtering-labels': FilteringLabelSchema,
	'business-impact-analysis': BusinessImpactAnalysisSchema,
	'asset-assessments': AssetAssessmentSchema,
	'escalation-thresholds': EscalationThresholdSchema,
	processings: processingSchema,
	'right-requests': rightRequestSchema,
	'data-breaches': dataBreachSchema,
	purposes: purposeSchema,
	'personal-data': personalDataSchema,
	'data-subjects': dataSubjectSchema,
	'data-recipients': dataRecipientSchema,
	'data-contractors': dataContractorSchema,
	'data-transfers': dataTransferSchema,
	'ebios-rm': ebiosRMSchema,
	'ebios-rm_duplicate': ebiosRMDuplicateSchema,
	'feared-events': fearedEventsSchema,
	'ro-to': roToSchema,
	stakeholders: StakeholderSchema,
	'strategic-scenarios': StrategicScenarioSchema,
	'attack-paths': AttackPathSchema,
	'operational-scenarios': operationalScenarioSchema,
	'security-exceptions': SecurityExceptionSchema,
	'quick-form-publications': QuickFormPublicationSchema,
	'quick-form-responses': QuickFormResponseSchema,
	findings: FindingSchema,
	'findings-assessments': FindingsAssessmentSchema,
	'posture-assessments': PostureAssessmentSchema,
	incidents: IncidentSchema,
	'timeline-entries': TimelineEntrySchema,
	'dora-incident-reports': DoraIncidentReportSchema,
	'task-templates': TaskTemplateSchema,
	'task-nodes': TaskNodeSchema,
	'elementary-actions': ElementaryActionSchema,
	'operating-modes': OperatingModeSchema,
	'kill-chains': KillChainSchema,
	'organisation-objectives': organisationObjectiveSchema,
	'organisation-issues': organisationIssueSchema,
	'quantitative-risk-studies': quantitativeRiskStudySchema,
	'quantitative-risk-scenarios': quantitativeRiskScenarioSchema,
	'quantitative-risk-hypotheses': quantitativeRiskHypothesisSchema,
	terminologies: TerminologySchema,
	'object-classifications': ObjectClassificationSchema,
	'classification-levels': ClassificationLevelSchema,
	'asset-class': AssetClassSchema,
	'custom-fields': CustomFieldDefinitionSchema,
	roles: RoleSchema,
	'generic-collections': GenericCollectionSchema,
	accreditations: AccreditationSchema,
	projects: ProjectSchema,
	'responsibility-roles': ResponsibilityRoleSchema,
	'responsibility-matrices': ResponsibilityMatrixSchema,
	'responsibility-matrix-activities': ResponsibilityMatrixActivitySchema,
	'responsibility-matrix-actors': ResponsibilityMatrixActorSchema,
	'responsibility-assignments': ResponsibilityAssignmentSchema,
	workflows: WorkflowSchema,
	'metric-definitions': MetricDefinitionSchema,
	'metric-instances': MetricInstanceSchema,
	'custom-metric-samples': CustomMetricSampleSchema,
	dashboards: DashboardSchema,
	'dashboard-widgets': DashboardWidgetSchema,
	'dashboard-text-widgets': DashboardWidgetSchema,
	'dashboard-builtin-widgets': DashboardWidgetSchema,
	teams: teamSchema,
	'document-containers': DocumentContainerSchema,
	'document-templates': DocumentTemplateSchema,
	'managed-documents': ManagedDocumentSchema,
	'document-revisions': DocumentRevisionSchema
};

export const modelSchema = (model: string) => {
	return SCHEMA_MAP[model] || z.object({});
};

export const composerSchema = z.object({
	risk_assessments: z.array(z.string().uuid())
});

export const webhookEndpointSchema = z.object({
	...NameDescriptionMixin,
	url: z.string().url(),
	event_types: z.string().array().nonempty(),
	is_active: z.boolean().default(true),
	secret: z.string().min(1).optional(),
	target_folders: z.string().uuid().optional().array().optional(),
	payload_format: z.enum(['thin', 'full']).default('full')
});

export const auditSinkSchema = z.object({
	...NameDescriptionMixin,
	id: z.string().optional(),
	transport: z.enum(['http', 'kafka']).default('http'),
	url: z.string().url().optional().or(z.literal('')),
	body_format: z.enum(['ocsf', 'raw']).default('ocsf'),
	body_wrapper: z.enum(['none', 'array']).default('none'),
	// HTTP: JSON of auth headers, parsed server-side.
	headers: z.string().optional(),
	auth_type: z.enum(['static', 'oauth2_client_credentials']).default('static'),
	// OAuth2: assembled server-side into oauth_config.
	token_url: z.string().url().optional().or(z.literal('')),
	client_id: z.string().optional(),
	client_secret: z.string().optional(),
	scope: z.string().optional(),
	// Kafka: assembled server-side into kafka_config {bootstrap_servers, topic, config}.
	bootstrap_servers: z.string().optional(),
	topic: z.string().optional(),
	security_protocol: z
		.enum(['PLAINTEXT', 'SSL', 'SASL_PLAINTEXT', 'SASL_SSL'])
		.default('PLAINTEXT'),
	sasl_mechanism: z.string().optional(),
	sasl_username: z.string().optional(),
	sasl_password: z.string().optional(),
	target_folders: z.string().uuid().optional().array().optional(),
	is_active: z.boolean().default(true)
});

export const activateTOTPSchema: ZodSchema = z.object({
	code: z
		.string()
		.regex(/^\d{6}$/)
		.min(6)
		.max(6)
});

export const registerWebAuthnSchema: ZodSchema = z.object({
	name: z.string().min(1).max(100),
	credential: z.any()
});
