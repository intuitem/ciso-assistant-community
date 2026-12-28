"""
Tests for tprm.dora_linter.

Scope: the subcontracting-chain linter (`lint_subcontracting_chains`) introduced
by the DORA Art. 28(2) subcontracting data model. Other linters in `dora_linter`
are covered implicitly by the broader tprm test suite; this file focuses on
invariants specific to SolutionSubcontractor chains.
"""

from django.test import TestCase

from iam.models import Folder
from tprm.dora_linter import (
    lint_cross_table_consistency,
    lint_main_entity,
    lint_provider_entities,
    lint_subcontracting_chains,
)
from tprm.models import (
    Contract,
    Entity,
    Solution,
    SolutionSubcontractor,
)


class LintSubcontractingChainsBase(TestCase):
    """Shared fixtures for the linter tests."""

    def setUp(self):
        self.folder = Folder.objects.create(name="Test Folder")
        self.main_entity = Entity.objects.create(
            name="Main FE",
            folder=self.folder,
            builtin=True,
            legal_identifiers={"LEI": "MAIN1234567890123456"},
        )
        self.direct_provider = Entity.objects.create(
            name="Direct Provider",
            folder=self.folder,
            legal_identifiers={"LEI": "DIRE1234567890123456"},
        )
        self.subcontractor = Entity.objects.create(
            name="Valid Sub",
            folder=self.folder,
            legal_identifiers={"LEI": "SUBX1234567890123456"},
        )
        self.solution = Solution.objects.create(
            name="Test Solution",
            provider_entity=self.direct_provider,
            dora_ict_service_type="eba_TA:S09",
        )
        self.contract = Contract.objects.create(
            name="Test Contract",
            ref_id="CA-LINT",
            folder=self.folder,
            provider_entity=self.direct_provider,
            beneficiary_entity=self.main_entity,
            is_intragroup=False,
            status=Contract.Status.ACTIVE,
        )
        self.contract.solutions.add(self.solution)

    def _errors(self, results):
        return [r for r in results if r["severity"] == "error"]

    def _warnings(self, results):
        return [r for r in results if r["severity"] == "warning"]

    def _oks(self, results):
        return [r for r in results if r["severity"] == "ok"]


class TestLintSubcontractingChainsEmpty(LintSubcontractingChainsBase):
    def test_empty_returns_no_results(self):
        """No chains anywhere → linter returns an empty result list."""
        results = lint_subcontracting_chains()
        self.assertEqual(results, [])


class TestLintSubcontractingChainsHappyPath(LintSubcontractingChainsBase):
    def test_valid_chain_produces_ok(self):
        """A well-formed chain returns an 'ok' result and no errors/warnings."""
        SolutionSubcontractor.objects.create(
            solution=self.solution, subcontractor=self.subcontractor
        )
        results = lint_subcontracting_chains()
        self.assertEqual(len(self._errors(results)), 0)
        self.assertEqual(len(self._warnings(results)), 0)
        self.assertEqual(len(self._oks(results)), 1)
        self.assertEqual(self._oks(results)[0]["category"], "Supply Chain (B_05.02)")


class TestLintSubcontractingChainsMissingLEI(LintSubcontractingChainsBase):
    def test_subcontractor_without_legal_identifier_errors(self):
        """Subcontractor with empty legal_identifiers → error severity."""
        no_id_sub = Entity.objects.create(
            name="Subcontractor Without LEI",
            folder=self.folder,
            legal_identifiers={},
        )
        SolutionSubcontractor.objects.create(
            solution=self.solution, subcontractor=no_id_sub
        )
        results = lint_subcontracting_chains()
        errors = self._errors(results)
        self.assertEqual(len(errors), 1)
        self.assertIn("no legal identifier", errors[0]["message"])
        self.assertEqual(errors[0]["object_id"], str(no_id_sub.id))

    def test_subcontractor_with_legacy_string_identifiers_errors(self):
        """Legacy non-dict legal_identifiers is reported, not a crash."""
        bad_sub = Entity.objects.create(name="Legacy Sub", folder=self.folder)
        Entity.objects.filter(pk=bad_sub.pk).update(legal_identifiers="LEI123")
        SolutionSubcontractor.objects.create(
            solution=self.solution, subcontractor=bad_sub
        )
        results = lint_subcontracting_chains()
        self.assertEqual(len(self._errors(results)), 1)

    def test_subcontractor_with_empty_string_lei_errors(self):
        """legal_identifiers with empty-string values also fails."""
        empty_id_sub = Entity.objects.create(
            name="Empty LEI Sub",
            folder=self.folder,
            legal_identifiers={"LEI": ""},
        )
        SolutionSubcontractor.objects.create(
            solution=self.solution, subcontractor=empty_id_sub
        )
        results = lint_subcontracting_chains()
        self.assertEqual(len(self._errors(results)), 1)


class TestLintSubcontractingChainsSelfLoop(LintSubcontractingChainsBase):
    def test_subcontractor_equal_to_direct_provider_errors(self):
        """Self-loop: subcontractor == solution.provider_entity → error.

        AbstractBaseModel.save() calls clean() which rejects this, so bypass
        via bulk_create to simulate a management command or raw SQL path that
        skipped validation. The linter is the safety net for exactly that case.
        """
        SolutionSubcontractor.objects.bulk_create(
            [
                SolutionSubcontractor(
                    solution=self.solution,
                    subcontractor=self.direct_provider,
                )
            ]
        )
        results = lint_subcontracting_chains()
        errors = self._errors(results)
        self.assertEqual(len(errors), 1)
        self.assertIn("direct provider", errors[0]["message"])


class TestLintSubcontractingChainsIntragroupBeneficiary(LintSubcontractingChainsBase):
    def test_intragroup_beneficiary_can_be_subcontractor_elsewhere(self):
        """
        An intragroup entity that is a beneficiary of some contracts can
        legitimately be a subcontractor in another solution's chain. The
        linter must NOT flag this — DORA's b.02.03 / b.03.03 templates exist
        for exactly this case.

        Explicit non-rule test: guards against over-broad validation.
        """
        # Create a subsidiary that's a beneficiary of another contract.
        subsidiary = Entity.objects.create(
            name="Subsidiary beneficiary",
            folder=self.folder,
            parent_entity=self.main_entity,
            legal_identifiers={"LEI": "SUBS1234567890123456"},
        )
        other_contract = Contract.objects.create(
            name="Other Contract",
            ref_id="CA-OTHER",
            folder=self.folder,
            provider_entity=self.direct_provider,
            beneficiary_entity=subsidiary,  # subsidiary as beneficiary
            is_intragroup=False,
            status=Contract.Status.ACTIVE,
        )
        other_sol = Solution.objects.create(
            name="Other Solution",
            provider_entity=self.direct_provider,
            dora_ict_service_type="eba_TA:S09",
        )
        other_contract.solutions.add(other_sol)

        # The same subsidiary is a subcontractor in a different solution's chain.
        SolutionSubcontractor.objects.create(
            solution=self.solution, subcontractor=subsidiary
        )
        results = lint_subcontracting_chains()
        # No errors or warnings for the legit intragroup-subcontractor case.
        self.assertEqual(len(self._errors(results)), 0)
        self.assertEqual(len(self._warnings(results)), 0)
        self.assertEqual(len(self._oks(results)), 1)


class TestLintSubcontractingChainsDraftExcluded(LintSubcontractingChainsBase):
    def test_draft_contract_chains_ignored(self):
        """Chains on draft-contract solutions are out of scope for the linter."""
        draft_contract = Contract.objects.create(
            name="Draft Contract",
            ref_id="CA-DRAFT",
            folder=self.folder,
            provider_entity=self.direct_provider,
            beneficiary_entity=self.main_entity,
            is_intragroup=False,
            status=Contract.Status.DRAFT,
        )
        no_id_sub = Entity.objects.create(
            name="Would-Error Sub",
            folder=self.folder,
            legal_identifiers={},
        )
        draft_solution = Solution.objects.create(
            name="Draft Solution",
            provider_entity=self.direct_provider,
            dora_ict_service_type="eba_TA:S09",
        )
        draft_contract.solutions.add(draft_solution)
        SolutionSubcontractor.objects.create(
            solution=draft_solution, subcontractor=no_id_sub
        )
        # Even though the subcontractor has no LEI, it's behind a Draft contract
        # and should be out of scope.
        results = lint_subcontracting_chains()
        self.assertEqual(len(self._errors(results)), 0)

    def test_dora_excluded_contract_chains_ignored(self):
        """Chains on dora_exclude=True contract solutions are out of scope."""
        excluded_contract = Contract.objects.create(
            name="Excluded Contract",
            ref_id="CA-EXCL",
            folder=self.folder,
            provider_entity=self.direct_provider,
            beneficiary_entity=self.main_entity,
            is_intragroup=False,
            status=Contract.Status.ACTIVE,
            dora_exclude=True,
        )
        no_id_sub = Entity.objects.create(
            name="Would-Error Sub 2",
            folder=self.folder,
            legal_identifiers={},
        )
        excl_solution = Solution.objects.create(
            name="Excluded Solution",
            provider_entity=self.direct_provider,
            dora_ict_service_type="eba_TA:S09",
        )
        excluded_contract.solutions.add(excl_solution)
        SolutionSubcontractor.objects.create(
            solution=excl_solution, subcontractor=no_id_sub
        )
        results = lint_subcontracting_chains()
        self.assertEqual(len(self._errors(results)), 0)


class TestLintSolutionsRegionDataLocation(LintSubcontractingChainsBase):
    def _location_results(self, storage_of_data, storage, processing):
        from core.models import Asset
        from tprm.dora_linter import lint_solutions

        asset = Asset.objects.create(
            name="Payments", folder=self.folder, is_business_function=True
        )
        self.solution.assets.add(asset)
        self.solution.storage_of_data = storage_of_data
        self.solution.data_location_storage = storage
        self.solution.data_location_processing = processing
        self.solution.save()
        return [
            (r["severity"], r["field"])
            for r in lint_solutions()
            if r["field"] in ("data_location_storage", "data_location_processing")
        ]

    def test_stored_data_needs_a_country_not_a_region(self):
        self.assertEqual(
            self._location_results(True, "EU", "FR"),
            [("error", "data_location_storage")],
        )

    def test_stored_data_needs_a_country_not_a_blank(self):
        self.assertEqual(
            self._location_results(True, "FR", ""),
            [("error", "data_location_processing")],
        )

    def test_region_without_stored_data_only_warns(self):
        self.assertEqual(
            self._location_results(False, "EEA", ""),
            [("warning", "data_location_storage")],
        )


class TestLintB0202KeyCollision(LintSubcontractingChainsBase):
    def setUp(self):
        from core.models import Asset

        super().setUp()
        self.function = Asset.objects.create(
            name="Payments", folder=self.folder, is_business_function=True
        )
        self.other = Solution.objects.create(
            name="Other Solution",
            provider_entity=self.direct_provider,
            dora_ict_service_type="eba_TA:S09",
        )
        self.contract.solutions.add(self.other)
        for solution, location in ((self.solution, "EU"), (self.other, "EEA")):
            solution.assets.add(self.function)
            solution.data_location_storage = location
            solution.dora_data_sensitiveness = "eba_ZZ:x791"
            solution.save()

    def _collisions(self):
        from tprm.dora_linter import lint_b_02_02_contracts

        return [
            w
            for w in self._warnings(lint_b_02_02_contracts())
            if "same b_02.02 row" in w["message"]
        ]

    def test_differing_values_on_same_key_warn(self):
        self.other.dora_data_sensitiveness = "eba_ZZ:x792"
        self.other.save()
        warnings = self._collisions()
        self.assertEqual(len(warnings), 1)
        self.assertEqual(warnings[0]["object_id"], str(self.contract.id))

    def test_same_values_on_same_key_do_not_warn(self):
        self.assertEqual(self._collisions(), [])

    def test_differing_storage_of_data_on_same_key_warns(self):
        self.other.storage_of_data = False
        self.other.data_location_storage = ""
        self.other.data_location_processing = "EEA"
        self.other.save()
        self.solution.storage_of_data = True
        self.solution.data_location_processing = "EU"
        self.solution.save()
        self.assertEqual(len(self._collisions()), 1)

    def test_distinct_locations_do_not_warn(self):
        self.other.data_location_storage = "FR"
        self.other.dora_data_sensitiveness = "eba_ZZ:x792"
        self.other.save()
        self.assertEqual(self._collisions(), [])


class TestLintProviderEntitiesIntragroup(LintSubcontractingChainsBase):
    def test_intragroup_provider_is_checked(self):
        """Intra-group providers are rows of b_05.01, so their fields are mandatory."""
        self.contract.is_intragroup = True
        self.contract.save()
        errors = self._errors(lint_provider_entities())
        self.assertEqual(
            {(e["object_id"], e["field"]) for e in errors},
            {
                (str(self.direct_provider.id), "country"),
                (str(self.direct_provider.id), "dora_provider_person_type"),
            },
        )


class TestLintMainEntityPersonType(LintSubcontractingChainsBase):
    """c0070 is only required of the main entity when it has a b_05.01 row."""

    def _severities(self):
        return [
            r["severity"]
            for r in lint_main_entity(self.main_entity)
            if r["field"] == "dora_provider_person_type"
        ]

    def _make_intragroup(self):
        self.direct_provider.parent_entity = self.main_entity
        self.direct_provider.save()
        self.contract.is_intragroup = True
        self.contract.save()

    def test_not_checked_without_intragroup_provider(self):
        self.assertEqual(self._severities(), [])

    def test_missing_person_type_errors_for_parent_of_provider(self):
        self._make_intragroup()
        self.assertEqual(self._severities(), ["error"])

    def test_person_type_set_is_ok(self):
        self._make_intragroup()
        self.main_entity.dora_provider_person_type = "eba_CT:x212"
        self.main_entity.save()
        self.assertEqual(self._severities(), ["ok"])

    def test_missing_person_type_errors_for_parent_of_subcontractor(self):
        self.subcontractor.parent_entity = self.main_entity
        self.subcontractor.save()
        SolutionSubcontractor.objects.create(
            solution=self.solution, subcontractor=self.subcontractor
        )
        self.assertEqual(self._severities(), ["error"])

    def test_not_checked_for_contracts_left_out_of_the_export(self):
        self._make_intragroup()
        for change in (
            {"status": Contract.Status.DRAFT},
            {"status": Contract.Status.ACTIVE, "dora_exclude": True},
        ):
            with self.subTest(**change):
                Contract.objects.filter(pk=self.contract.pk).update(**change)
                self.assertEqual(self._severities(), [])


class TestLintB0502MissingContractReason(LintSubcontractingChainsBase):
    def test_intragroup_is_not_given_as_reason(self):
        """Intra-group contracts belong in b_05.02, only the real reason is named."""
        self.contract.is_intragroup = True
        self.contract.save()
        self.solution.dora_ict_service_type = ""
        self.solution.save()
        messages = [
            r["message"]
            for r in lint_cross_table_consistency()
            if "supply chain report" in r["message"]
        ]
        self.assertEqual(
            messages,
            [
                "Contract 'CA-LINT' will not appear in the supply chain report: "
                "all its solutions are missing ICT service type"
            ],
        )
