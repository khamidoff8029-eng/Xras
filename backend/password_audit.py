"""Password-only audit independent of Package 13. Never stores request values."""
import logging
import secrets
from fastapi import HTTPException


async def change_user_password(database, uid, fields, actor, now):
    target = await database.users.find_one({'id': uid}, {'_id': 0, 'id': 1, 'customer_id': 1})
    if not target:
        raise HTTPException(404, 'Kullanıcı bulunamadı')
    event_id = secrets.token_hex(16)
    event = {'_id': event_id, 'actor_id': actor['id'], 'actor_role': actor['role'],
             'customer_id': target.get('customer_id'), 'resource_id': uid, 'resource_type': 'users',
             'action': 'reset_manager_password', 'outcome': 'pending', 'created_at': now()}
    try:
        await database.audit_events.insert_one(event)
    except Exception:
        raise HTTPException(503, 'Denetim kaydı oluşturulamadı; işlem uygulanmadı') from None
    try:
        result = await database.users.update_one({'id': uid}, {'$set': fields, '$inc': {'token_version': 1}})
        if not result.matched_count:
            raise HTTPException(404, 'Kullanıcı bulunamadı')
    except Exception as error:
        try:
            await database.audit_events.update_one({'_id': event_id}, {'$set': {
                'outcome': 'failed' if isinstance(error, HTTPException) else 'uncertain', 'finished_at': now()}})
        except Exception:
            logging.getLogger(__name__).warning('Password audit finalization failed')
        raise
    try:
        await database.audit_events.update_one({'_id': event_id}, {'$set': {'outcome': 'success', 'finished_at': now()}})
    except Exception:
        # The password was changed. Keep the pending intent, do not claim rollback.
        logging.getLogger(__name__).warning('Password audit finalization failed')
    return await database.users.find_one({'id': uid}, {'_id': 0, 'password_hash': 0})
