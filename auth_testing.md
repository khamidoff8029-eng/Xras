# Xras Auth Testing Playbook

## Step 1: MongoDB Verification
```
mongosh
use test_database
db.users.find({role: "xras"}).pretty()
db.users.findOne({}, {password_hash: 1})
```
Verify: bcrypt hash starts with `$2b$`, unique index on users.email, login_attempts.identifier, password_reset_tokens.expires_at (TTL).

## Step 2: API Testing (Bearer token flow)
```
curl -X POST http://localhost:8001/api/auth/login -H "Content-Type: application/json" -d '{"email":"khamidoff8029@gmail.com","password":"Xras2026!"}'
# returns {access_token, user:{...}}
TOKEN=<access_token>
curl http://localhost:8001/api/auth/me -H "Authorization: Bearer $TOKEN"
```
Login returns user object + access_token. /me returns same user via Bearer header.

## Step 3: Tenant isolation
```
# Manager A token must NOT see Manager B data:
curl http://localhost:8001/api/branches -H "Authorization: Bearer $MANAGER_A_TOKEN"  # only A branches
curl http://localhost:8001/api/branches/<B_BRANCH_ID> -H "Authorization: Bearer $MANAGER_A_TOKEN"  # 404
curl http://localhost:8001/api/customers -H "Authorization: Bearer $MANAGER_A_TOKEN"  # 403
```
