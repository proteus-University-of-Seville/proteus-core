# ==========================================================================
# File: test_email_functions.py
# Description: pytest file for the is_valid_email XSLT function of the basic
#              plugin (resources/plugins/basic/proteus_xslt_basics.py)
# Date: 29/11/2026
# Version: 0.1
# Author: Amador Durán Toro
# ==========================================================================

# --------------------------------------------------------------------------
# Standard library imports
# --------------------------------------------------------------------------

import sys
from pathlib import Path

# --------------------------------------------------------------------------
# Third party imports
# --------------------------------------------------------------------------

import pytest
import lxml.etree as ET

# --------------------------------------------------------------------------
# Project specific imports
# --------------------------------------------------------------------------

PLUGIN_DIR = Path("resources/plugins").resolve()
if str(PLUGIN_DIR) not in sys.path:
    sys.path.insert(0, str(PLUGIN_DIR))

from basic.proteus_xslt_basics import is_valid_email  # noqa: E402


# --------------------------------------------------------------------------
# Tests
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "email",
    [
        "mail@organization.com",
        "ana.lopez+madeja@us.es",
        "  padded@example.org  ",
        "user@sub.domain.co.uk",
    ],
)
def test_valid_emails(email):
    assert is_valid_email(None, email)


@pytest.mark.parametrize(
    "email",
    [
        "",
        "   ",
        "plainaddress",
        "@us.es",
        "user@",
        "user@localhost",
        "user@@us.es",
        "us er@us.es",
        "user@us..es",
        "user@.us.es",
        "user@us.es.",
        None,
    ],
)
def test_invalid_emails(email):
    assert not is_valid_email(None, email)


def test_email_node_set():
    """
    XSLT passes node-sets as lists of elements.
    """
    element = ET.fromstring('<stringProperty name="email"><![CDATA[a@b.org]]></stringProperty>')
    assert is_valid_email(None, [element])
    assert not is_valid_email(None, [])
