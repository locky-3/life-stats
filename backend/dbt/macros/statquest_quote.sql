{#- Render a Python/Jinja string as a SQL string literal (single quotes doubled).
    Values are also validated in Python before dbt runs; this is defence in depth. -#}
{% macro statquest_quote(value) -%}
'{{ value | string | replace("'", "''") }}'
{%- endmacro %}
