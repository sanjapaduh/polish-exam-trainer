# Backup container: PostgreSQL client tools, age (https://age-encryption.org) to encrypt copies
# with the owner's public key, and rclone (https://rclone.org) to upload the encrypted copies to
# external storage. Multi-arch (amd64, arm64).
FROM postgres:17-alpine
RUN apk add --no-cache age rclone
