"""Display names only: historical account keys and source proofs stay unchanged."""
def account_label(name):
    return {'основной': 'Облигационный', 'облигации': 'Облигационный',
            'акции': 'Акционный', 'иис': 'ИИС'}.get(str(name).casefold(), str(name))


def account_scope_name(combo):
    """Resolve the stored name by stable account ID, separately from display text."""
    return getattr(combo,"source_account_names",{}).get(combo.currentData(),combo.currentText())
