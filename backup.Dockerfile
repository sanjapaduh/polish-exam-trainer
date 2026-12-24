# Backup container: PostgreSQL client tools plus age (https://age-encryption.org) to encrypt
# copies with the owner's public key before they leave the server. Multi-arch (amd64, arm64).
FROM postgres:17-alpine
RUN apk add --no-cache age
