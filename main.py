import asyncio

import uvicorn
from aiogram import Bot, Dispatcher
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import BotCommand

from notebot import admin, api, bot as bot_handlers, config, db, friends


async def main() -> None:
    await db.init()
    bot = Bot(token=config.BOT_TOKEN)
    dp = Dispatcher(storage=MemoryStorage())
    ban = bot_handlers.BanMiddleware()
    dp.message.outer_middleware(ban)
    dp.callback_query.outer_middleware(ban)
    dp.include_router(admin.router)
    dp.include_router(friends.router)
    dp.include_router(bot_handlers.router)
    await bot.set_my_commands([BotCommand(command="start", description="Menu"),
                               BotCommand(command="login", description="Log in to the game: /login code"),
                               BotCommand(command="admin", description="Admin panel (admins only)")])
    server = uvicorn.Server(uvicorn.Config(api.app, host=config.API_HOST, port=config.API_PORT, log_level="info"))
    # the bot (long polling, needs no open port), API and 12h DB auto-backup run in one process
    await asyncio.gather(dp.start_polling(bot), server.serve(), bot_handlers.backup_loop(bot))


if __name__ == "__main__":
    asyncio.run(main())
