---
name: batch-actions
description: >-
  How the model-table batch actions work (bulk delete, change field, change/add/remove M2M, change folder)
  and how to add or adjust them for a model. Use when adding batch actions to a model, touching
  table.ts batchActions, BatchActionBar, BatchActionModal or BaseModelViewSet.batch_action.
---

# Batch actions

Allows users to select multiple rows in model tables and perform bulk operations (delete, change field, change M2M, change folder).

**Key files:**

| File | Role |
|------|------|
| `backend/core/views.py` → `BaseModelViewSet.batch_action` | Backend endpoint — inherited by all ViewSets (core + tprm + other apps) |
| `frontend/src/lib/utils/table.ts` → `batchActions` / `getBatchActions()` | Per-model config: which actions are available, with what options endpoint and field |
| `frontend/src/lib/components/ModelTable/ModelTable.svelte` | Selection state (checkboxes, select-all), renders `BatchActionBar` when items selected |
| `frontend/src/lib/components/ModelTable/BatchActionBar.svelte` | Toolbar with action buttons, sends `POST /{model}/batch-action` |
| `frontend/src/lib/components/Modals/BatchActionModal.svelte` | Confirmation modal — delete confirmation, dropdown for single-value, searchable multi-select for M2M |
| `frontend/src/routes/(app)/(internal)/[model=urlmodel]/batch-action/+server.ts` | SvelteKit proxy route forwarding to backend |

**Backend action types** (payload: `{ action, ids, field, value }`):

- `delete` — deletes objects (skips builtin/urn)
- `change_field` — sets a simple field value (validated by the model's WriteSerializer)
- `change_m2m` — sets a ManyToMany field (validated by the model's WriteSerializer)
- `add_m2m` — appends values to a ManyToMany field without removing existing ones (merges with current values)
- `remove_m2m` — removes specified values from a ManyToMany field, keeping the rest
- `change_folder` — sets the `folder` ForeignKey to a different Folder

**How to add/adjust batch actions for a model:**

1. **Frontend only** (common case): Add/edit an entry in `batchActions` in `table.ts`. Each action needs:
   - `type`: one of `delete`, `change_field`, `change_m2m`, `change_folder`
   - `label`: i18n key (add to `messages/en.json` if new)
   - `icon`: FontAwesome class
   - `field`: backend field name (for `change_field`/`change_m2m`)
   - `optionsEndpoint`: where to fetch choices. Use `{model}/{field}` for filter-style endpoints (status, priority, etc.), `actors` for all actors (owner/assignee), `folders?content_type=DO&content_type=GL` for domains
   - `multiSelect`: set `true` for M2M fields (shows searchable checkbox list instead of dropdown)
2. **New field type**: No backend change needed — the model's WriteSerializer handles validation

**Important constraints:**

- Do NOT add `change_folder` to models whose folder is forced by a parent on save (e.g. `risk-scenarios` → `self.folder = self.risk_assessment.folder`). The save will silently overwrite the change.
- Batch actions only appear when `deleteForm` is provided to `ModelTable` (i.e. on standard list pages, not embedded sub-tables)
- `requirement-assessments` intentionally has no delete action (they're children of compliance assessments)
- The `optionsEndpoint` for M2M actor fields should point to `actors` (all actors), NOT to model-specific filter endpoints like `applied-controls/owner` which only return actors already assigned to existing objects
- Batch actions are strictly opt-in: `getBatchActions()` returns `[]` for models not in `batchActions`. Never add a default fallback — sensitive models like `users`, `frameworks`, `folders` must not get bulk actions implicitly
