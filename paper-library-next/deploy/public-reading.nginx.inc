# Compatibility filename. All paper routes inherit the existing Feishu gateway.
# The service is bound to loopback. Preserve the existing /papers/api/ proxy
# (including its auth_request and forwarded headers).
location = /papers/manage {
    try_files /papers/index.html =404;
}
location = /papers/manage/ {
    return 302 /papers/manage;
}

# Upload & community AI endpoints need larger body limits and read timeouts than
# the platform's default 2m / 60s settings. When deploying behind unified-platform
# Nginx, merge the settings below into a dedicated location matching /papers/api/
# with the exact same auth_request + proxy_set_header directives:
#
# location = /papers/api/community/upload {
#     client_max_body_size 130m;
#     proxy_read_timeout 300s;
#     proxy_send_timeout 300s;
#     proxy_request_buffering off;
#     # ... copy auth_request & proxy_set_header from /papers/api/ ...
#     proxy_pass http://127.0.0.1:4186/api/community/upload$is_args$args;
# }
# location ^~ /papers/api/community/ {
#     proxy_read_timeout 180s;
#     # ... copy auth_request & proxy_set_header from /papers/api/ ...
#     proxy_pass http://127.0.0.1:4186/api/community/;
# }
