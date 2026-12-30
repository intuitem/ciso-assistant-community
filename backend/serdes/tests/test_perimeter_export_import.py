"""Perimeters in domain export / import: the reference link is carried."""

import io

import pytest

from core.models import Perimeter
from iam.models import Folder, Role, RoleAssignment, User, UserGroup
from serdes.domain_io import export_domain, import_objects, process_uploaded_file


@pytest.mark.django_db
def test_reference_link_survives_round_trip():
    root = Folder.get_root_folder()
    user = User.objects.create_user("perimeter-export@test.com")
    group = UserGroup.objects.create(name="per-admins", folder=root)
    group.user_set.add(user)
    RoleAssignment.objects.create(
        user_group=group,
        role=Role.objects.get(name="BI-RL-ADM"),
        folder=root,
        is_recursive=True,
    ).perimeter_folders.add(root)
    domain = Folder.objects.create(
        name="PER Source",
        parent_folder=root,
        content_type=Folder.ContentType.DOMAIN,
    )
    link = "https://cmdb.example.com/item/42"
    Perimeter.objects.create(name="Linked", folder=domain, reference_link=link)
    Perimeter.objects.create(name="Plain", folder=domain)

    response = export_domain(domain, user)
    assert response.status_code == 200
    json_dump = process_uploaded_file(io.BytesIO(response.content))
    domain.delete()
    import_objects(
        json_dump, domain_name="PER Imported", load_missing_libraries=True, user=user
    )

    links = dict(
        Perimeter.objects.filter(folder__name="PER Imported").values_list(
            "name", "reference_link"
        )
    )
    assert links["Linked"] == link
    assert not links["Plain"]
