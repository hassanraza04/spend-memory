{% macro normalized_amount_text(column_name) %}
trim(regexp_replace({{ column_name }}, '^[A-Z]{3}\s*', ''))
{% endmacro %}

{% macro parsed_amount(column_name) %}
try_cast({{ normalized_amount_text(column_name) }} as bigint)
{% endmacro %}

{% macro amount_is_integer(column_name, parsed_column_name) %}
regexp_full_match({{ normalized_amount_text(column_name) }}, '[+-]?[0-9]+')
and {{ parsed_column_name }} is not null
and {{ parsed_column_name }} between -{{ largest_safe_amount() }} and {{ largest_safe_amount() }}
{% endmacro %}

{# The largest integer a browser can show exactly. Also keeps sums inside bigint. #}
{% macro largest_safe_amount() %}9007199254740991{% endmacro %}

{% macro currency_is_supported(column_name) %}
regexp_full_match({{ column_name }}, '[A-Z]{3}')
{% endmacro %}

{# ISO 4217 minor-unit digits for currencies that do not use two. #}
{% macro currency_exponent(column_name) %}
case
  when {{ column_name }} in ('BHD', 'IQD', 'JOD', 'KWD', 'LYD', 'OMR', 'TND') then 3
  when {{ column_name }} in ('BIF', 'CLP', 'DJF', 'GNF', 'ISK', 'JPY', 'KMF', 'KRW', 'PYG', 'RWF', 'UGX', 'VND', 'VUV', 'XAF', 'XOF', 'XPF') then 0
  else 2
end
{% endmacro %}

{% macro amount_minor(parsed_column_name) %}
abs({{ parsed_column_name }})
{% endmacro %}

{% macro direction(parsed_column_name) %}
case when {{ parsed_column_name }} < 0 then 'debit' else 'credit' end
{% endmacro %}

{% macro generate_schema_name(custom_schema_name, node) -%}
{{ custom_schema_name | trim if custom_schema_name is not none else target.schema }}
{%- endmacro %}
