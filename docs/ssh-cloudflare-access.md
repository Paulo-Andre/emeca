# SSH pelo navegador em ssh.edupa.com.br

1. Mantenha a sessão SSH atual aberta. No Zero Trust, identifique o túnel que atende este servidor e preserve as rotas existentes.
2. Crie a aplicação Access **Self-hosted** para `ssh.edupa.com.br`. Habilite renderização SSH no navegador e limite a política Allow às identidades administrativas aprovadas com MFA. O prefixo do e-mail precisa corresponder ao usuário Linux. Valide essa correspondência antes de publicar a rota.
3. No túnel, adicione a rota pública `ssh.edupa.com.br` para o serviço SSH `localhost:22`. Para túnel localmente gerenciado, a entrada abaixo vai antes da regra final de fallback. Aplique a mudança pelo método de configuração do túnel existente.

```yaml
- hostname: ssh.edupa.com.br
  service: ssh://localhost:22
```

4. Em uma janela separada, confirme que uma identidade autorizada abre o terminal e consegue executar `id` e `hostname`. Confirme que uma identidade fora da política recebe bloqueio. Confira o caminho de recuperação antes de retirar rotas alternativas ou restringir a porta 22. Para reverter a publicação, desabilite apenas a rota e a aplicação novas.

Documentação da Cloudflare sobre o [túnel SSH no navegador](https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/use-cases/ssh/ssh-browser-rendering/) e as [políticas da aplicação Access](https://developers.cloudflare.com/cloudflare-one/access-controls/applications/non-http/browser-rendering/).
