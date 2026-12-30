# Observabilidade

Stack privada: Grafana, Prometheus, Alertmanager, Loki, Alloy, Node Exporter,
cAdvisor e Blackbox Exporter.

A stack é opcional e usa o perfil `observability`, para não consumir recursos
quando desnecessária. O `setup.sh` liga e prepara tudo: escolha **monitoramento**. Os
endereços vigiados ficam em `prometheus/alvos/*.yml`; edite para incluir os seus projetos.

- Grafana: http://grafana.lab ou http://<IP>:3001
- Usuário inicial: `admin`; senha em `observability/secrets/grafana_admin_password`
- Métricas: retenção de 15 dias / limite de 8 GB
- Logs: retenção de 7 dias
- Alertas: enviados ao primeiro ID de TELEGRAM_USER_ID
- Interfaces internas não publicam portas no host

## Operação

Antes da primeira subida, crie a senha local do Grafana (ela não é versionada):

    install -d -m 700 observability/secrets
    openssl rand -base64 32 > observability/secrets/grafana_admin_password
    chmod 600 observability/secrets/grafana_admin_password

Suba a stack de observabilidade:

    docker compose --profile observability up -d
    docker compose --profile observability ps
    docker compose --profile observability logs --tail=100 prometheus alertmanager loki alloy grafana
    docker compose --profile observability restart prometheus alertmanager loki alloy grafana

Validação:

    docker compose config --quiet
    docker compose exec prometheus promtool check config /etc/prometheus/prometheus.yml
    docker compose exec prometheus promtool check rules /etc/prometheus/rules/homelab.yml
    docker compose exec alertmanager amtool check-config /etc/alertmanager/alertmanager.yml

O arquivo da senha tem permissão `0600` e o diretório `secrets/` é ignorado pelo
Git. Prometheus, Loki, Alertmanager e exporters ficam somente nas redes Docker.
