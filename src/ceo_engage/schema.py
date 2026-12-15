"""Dataverse schema definitions for the CEO Engagement Copilot Studio Agent.

Tables use the `er_ceo*` namespace under the `Evan` (`er`) publisher so they
coexist cleanly with system Dynamics tables (`account`, `contact`, `systemuser`)
and support fast single-call Dataverse connector reads and writes from Copilot Studio.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Tuple

PUBLISHER_UNIQUE_NAME = "Evan"
PUBLISHER_PREFIX = "er"
PUBLISHER_OPTION_PREFIX = 12221

SOLUTION_UNIQUE_NAME = "ceoengageagent"
SOLUTION_DISPLAY_NAME = "CEO Engagement Agent"
DATA_SOLUTION_UNIQUE_NAME = "ceoengageagent_data"
DATA_SOLUTION_DISPLAY_NAME = "CEO Engagement Agent Data"
BOT_SCHEMA_NAME = "er_ceoengagementbot"
BOT_DISPLAY_NAME = "CEO Engagement Agent"
CONN_REF_LOGICAL_NAME = "er_ceodataverse"
CONN_REF_DISPLAY_NAME = "CEO Engagement Dataverse"


@dataclass(frozen=True)
class ColumnSpec:
    logical: str
    display: str
    kind: str  # "string" | "memo" | "int" | "bool" | "date"
    max_len: int = 200
    required: bool = False
    searchable: bool = True


@dataclass(frozen=True)
class TableSpec:
    logical: str
    entity_set: str
    display: str
    plural: str
    description: str
    primary_name: str
    primary_display: str
    alt_key_schema: str
    alt_key_attrs: Tuple[str, ...]
    columns: Tuple[ColumnSpec, ...]


TABLES: Tuple[TableSpec, ...] = (
    TableSpec(
        logical="er_ceouser",
        entity_set="er_ceousers",
        display="CEO User",
        plural="CEO Users",
        description="Recognized SLT Engagement Agent users, their Entra/portal roles, and executive portfolio scope.",
        primary_name="er_name",
        primary_display="Full Name",
        alt_key_schema="er_ceouser_email_key",
        alt_key_attrs=("er_email",),
        columns=(
            ColumnSpec("er_userid", "User ID", "int", required=True),
            ColumnSpec("er_firstname", "First Name", "string", max_len=100, required=True),
            ColumnSpec("er_lastname", "Last Name", "string", max_len=100),
            ColumnSpec("er_email", "Email", "string", max_len=255, required=True),
            ColumnSpec("er_rolename", "Role Name", "string", max_len=100, required=True),
            ColumnSpec("er_supportedexecutives", "Supported Executives", "string", max_len=500),
            ColumnSpec("er_cosname", "Chief of Staff", "string", max_len=200),
            ColumnSpec("er_eaname", "Executive Assistant", "string", max_len=200),
        ),
    ),
    TableSpec(
        logical="er_ceoaccount",
        entity_set="er_ceoaccounts",
        display="CEO Account",
        plural="CEO Accounts",
        description="Customer, partner, and government accounts with aliases, classifications (Top 50, A-list, Government, Domain), and contacts.",
        primary_name="er_name",
        primary_display="Account Name",
        alt_key_schema="er_ceoaccount_name_key",
        alt_key_attrs=("er_name",),
        columns=(
            ColumnSpec("er_accountid", "Account ID", "int"),
            ColumnSpec("er_aliases", "Aliases", "string", max_len=500),
            ColumnSpec("er_istop50", "Top 50", "string", max_len=30),
            ColumnSpec("er_isalist", "A-List", "string", max_len=30),
            ColumnSpec("er_isgovernment", "Government", "string", max_len=30),
            ColumnSpec("er_domain", "Domain", "string", max_len=200),
            ColumnSpec("er_contacts", "Account Contacts", "memo", max_len=4000),
        ),
    ),
    TableSpec(
        logical="er_ceosupportmapping",
        entity_set="er_ceosupportmappings",
        display="CEO Support Mapping",
        plural="CEO Support Mappings",
        description="Executive support mappings linking each Executive to their Chief of Staff and Executive Assistant.",
        primary_name="er_name",
        primary_display="Executive Name",
        alt_key_schema="er_ceosupport_exec_key",
        alt_key_attrs=("er_name",),
        columns=(
            ColumnSpec("er_executiveemail", "Executive Email", "string", max_len=255),
            ColumnSpec("er_cosname", "Chief of Staff", "string", max_len=200),
            ColumnSpec("er_cosemail", "Chief of Staff Email", "string", max_len=255),
            ColumnSpec("er_eaname", "Executive Assistant", "string", max_len=200),
            ColumnSpec("er_eaemail", "Executive Assistant Email", "string", max_len=255),
        ),
    ),
    TableSpec(
        logical="er_ceoengagement",
        entity_set="er_ceoengagements",
        display="CEO Engagement",
        plural="CEO Engagements",
        description="Planned, Completed, and Cancelled executive engagements, attendees, recap versions, notes, and outcomes.",
        primary_name="er_name",
        primary_display="Engagement Title",
        alt_key_schema="er_ceoengagement_key",
        alt_key_attrs=("er_engagementkey",),
        columns=(
            ColumnSpec("er_engagementkey", "Engagement Key", "string", max_len=200, required=True),
            ColumnSpec("er_engagementid", "Engagement Number", "int"),
            ColumnSpec("er_accountname", "Account Name", "string", max_len=200, required=True),
            ColumnSpec("er_accountaliases", "Account Aliases", "string", max_len=500),
            ColumnSpec("er_meetingdate", "Meeting Date", "date", required=True),
            ColumnSpec("er_status", "Status", "string", max_len=50, required=True),
            ColumnSpec("er_executivename", "Primary Executive", "string", max_len=200, required=True),
            ColumnSpec("er_leadtrackername", "Lead Tracker", "string", max_len=200),
            ColumnSpec("er_attendees", "Attendees", "string", max_len=2000),
            ColumnSpec("er_recapversion", "Recap Version", "int"),
            ColumnSpec("er_recapcontent", "Recap Notes", "memo", max_len=16000),
            ColumnSpec("er_outcomesummary", "Outcome Summary", "memo", max_len=8000),
            ColumnSpec("er_submittedby", "Submitted By", "string", max_len=200),
        ),
    ),
    TableSpec(
        logical="er_ceoaction",
        entity_set="er_ceoactions",
        display="CEO Action",
        plural="CEO Actions",
        description="Account-level and engagement-linked action items (A-NN) with owner, tracker, due date, status, and chronological change history.",
        primary_name="er_name",
        primary_display="Action Reference",
        alt_key_schema="er_ceoaction_ref_key",
        alt_key_attrs=("er_name",),
        columns=(
            ColumnSpec("er_actionid", "Action Number", "int"),
            ColumnSpec("er_description", "Action Description", "memo", max_len=4000, required=True),
            ColumnSpec("er_accountname", "Account Name", "string", max_len=200, required=True),
            ColumnSpec("er_engagementtitle", "Engagement Title", "string", max_len=300),
            ColumnSpec("er_engagementkey", "Engagement Key", "string", max_len=200),
            ColumnSpec("er_status", "Status", "string", max_len=50, required=True),
            ColumnSpec("er_duedate", "Due Date", "date", required=True),
            ColumnSpec("er_ownername", "Owner", "string", max_len=200, required=True),
            ColumnSpec("er_trackername", "Tracker", "string", max_len=200, required=True),
            ColumnSpec("er_createdby", "Created By", "string", max_len=200),
            ColumnSpec("er_createddate", "Created Date", "date"),
            ColumnSpec("er_version", "Version", "int"),
            ColumnSpec("er_history", "Action History", "memo", max_len=16000),
        ),
    ),
    TableSpec(
        logical="er_ceorecapversion",
        entity_set="er_ceorecapversions",
        display="CEO Recap Version",
        plural="CEO Recap Versions",
        description="Immutable versioned meeting recap history (v1, v2, ...) linked to each CEO Engagement so later recaps never overwrite earlier versions.",
        primary_name="er_name",
        primary_display="Recap Version Key",
        alt_key_schema="er_ceorecapversion_key",
        alt_key_attrs=("er_name",),
        columns=(
            ColumnSpec("er_engagementkey", "Engagement Key", "string", max_len=200, required=True),
            ColumnSpec("er_accountname", "Account Name", "string", max_len=200, required=True),
            ColumnSpec("er_executivename", "Primary Executive", "string", max_len=200, required=True),
            ColumnSpec("er_meetingdate", "Meeting Date", "date", required=True),
            ColumnSpec("er_versionnumber", "Version Number", "int", required=True),
            ColumnSpec("er_recapcontent", "Recap Notes", "memo", max_len=16000),
            ColumnSpec("er_outcomesummary", "Outcome Summary", "memo", max_len=8000),
            ColumnSpec("er_submittedby", "Submitted By", "string", max_len=200),
            ColumnSpec("er_submitteddate", "Submitted Date", "date"),
        ),
    ),
)

VALID_ACTION_STATUSES = ("Created", "In Progress", "Blocked", "Completed", "Cancelled")
VALID_ENGAGEMENT_STATUSES = ("Planned", "Completed", "Cancelled")
VALID_ROLES = ("Business Admin", "Chief of Staff", "Executive Assistant", "Executive", "Downstream Recipient")
