import os
import logging
import asyncio
from telegram import Update, InlineKeyboardMarkup, InlineKeyboardButton
from telegram.ext import Application, CommandHandler, CallbackQueryHandler, MessageHandler, filters, ContextTypes, ChatMemberHandler
from dotenv import load_dotenv
from pdf_operations import PDFOperations
from postgres import Postgres

load_dotenv()

logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    level=logging.INFO
)
logger = logging.getLogger(__name__)

class PDFBot:
    def __init__(self):
        self.token = os.getenv('TELEGRAM_BOT_TOKEN')
        if not self.token:
            raise ValueError("TELEGRAM_BOT_TOKEN не найден в переменных окружения")
        
        self.pdf_ops = PDFOperations()
        self.db  = Postgres()

        self.last_state_message = {}
        self.reset_question_message = {}

        self.user_current_type = {}

        self.pending_upload = {}
        self.user_images = {}
        self.user_word_files = {}
        self.user_pdf_files = {}


    def inline_keyboard(self, buttons):
        return InlineKeyboardMarkup([
            [InlineKeyboardButton(text, callback_data=data)] for text, data in buttons
        ])
    
    async def start(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        try:
            start_param = None
            if context.args:
                start_param = context.args[0]
            user_data = update.message.from_user
            user = {
                'telegram_id': user_data.id,
                'first_name': user_data.first_name,
                'last_name': user_data.last_name,
                'username': user_data.username,
                'language_code': user_data.language_code,
                'is_premium': getattr(user_data, 'is_premium', False),
                'from_source': start_param,
            }
            self.db.save_user(user)

            state = self.get_current_state(
                user_data.id, user_data.language_code,
                self.user_current_type.get(user_data.id))
            return await self.send_state_message(update, state['text'], state['menu'])
        except Exception as e:
            print(f"cannot save user: {e}")

    async def admin(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handle administrator broadcast command.

        Usage: `/admin <password> <message>`
        The command must include the password and the text to send; the bot
        will iterate through all users and send one message per second.
        """
        try:
            user_data = update.message.from_user

            admin_password = os.getenv('ADMIN_PASSWORD')
            if not context.args:
                return await update.message.reply_text("Пожалуйста, укажите пароль админа")

            provided = context.args[0]
            if provided != admin_password:
                return await update.message.reply_text("❌ Неверный пароль админа")

            full = update.message.text or ""
            message = None
            if len(context.args) > 1:
                message = " ".join(context.args[1:])
            else:
                parts = full.split(maxsplit=2)
                if len(parts) >= 3:
                    message = parts[2]
            if not message:
                return await update.message.reply_text(
                    "Укажите текст сообщения сразу после пароля, в том же сообщении или с новой строки."
                )

            users = self.db.get_all_users()
            sent = 0
            for uid in users:
                try:
                    await context.bot.send_message(chat_id=uid, text=message)
                    sent += 1
                except Exception as e:
                    if "429" in str(e):
                        await asyncio.sleep(1)
                        try:
                            await context.bot.send_message(chat_id=uid, text=message)
                            sent += 1
                        except Exception:
                            pass
                await asyncio.sleep(1)
            await update.message.reply_text(f"✅ Рассылка отправлена: {sent} пользователям")
        except Exception as e:
            print(f"cannot send msg to user: {e}")

    async def user_blocked_bot(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        try:
            chat_member = update.my_chat_member
            new_status = chat_member.new_chat_member.status
            user_id = chat_member.from_user.id

            if new_status in ['kicked', 'left']:
                self.db.mark_user_deleted(user_id)

        except Exception as e:
            print(f"error in user_blocked_bot: {e}")

    def add_to_pending(self, user_id, pending_type, file_path):
        pu = self.pending_upload.setdefault(user_id, {
            "type": pending_type,
            "paths": []
        })

        if pu["type"] != pending_type:
            pu["type"] = pending_type
            pu["paths"] = []

        pu["paths"].append(file_path)

    async def button_callback(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        query = update.callback_query
        data = query.data
        user_id = query.from_user.id

        await query.answer()

        if data.startswith("reset_to_"):
            new_type = data.replace("reset_to_", "")
            self.user_current_type[user_id] = new_type

            self.user_images.pop(user_id, None)
            self.user_word_files.pop(user_id, None)
            self.user_pdf_files.pop(user_id, None)

            pending = self.pending_upload.get(user_id)
            if pending:
                if pending["type"] == "images":
                    self.user_images.setdefault(user_id, []).extend(pending["paths"])
                elif pending["type"] == "word":
                    self.user_word_files.setdefault(user_id, []).extend(pending["paths"])
                elif pending["type"] == "pdf":
                    self.user_pdf_files[user_id] = pending["paths"]
                self.pending_upload.pop(user_id, None)

            old_msg_id = self.last_state_message.get(user_id)
            if old_msg_id:
                try:
                    await update.get_bot().delete_message(chat_id=query.message.chat_id, message_id=old_msg_id)
                except Exception as e:
                    print("Cannot delete message:", e)

            state = self.get_current_state(
                user_id, query.from_user.language_code,
                new_type)
            new_msg = await query.edit_message_text(
                text = state['text'],
                reply_markup=state['menu'],
                parse_mode="MarkdownV2"
            )
            self.last_state_message[user_id] = new_msg.message_id
            self.reset_question_message.pop(user_id, None)
            return
        if data == "cancel_reset":
            old_msg_id = self.last_state_message.get(user_id)
            if old_msg_id:
                try:
                    await update.get_bot().delete_message(chat_id=query.message.chat_id, message_id=old_msg_id)
                except Exception as e:
                    print("Cannot delete message:", e)

            state = self.get_current_state(
                user_id, query.from_user.language_code,
                self.user_current_type.get(user_id))
            new_msg = await query.edit_message_text(
                text = state['text'],
                reply_markup=state['menu'],
                parse_mode="MarkdownV2"
            )
            self.last_state_message[user_id] = new_msg.message_id
            self.reset_question_message.pop(user_id, None)
            return
        if data == "create_pdf_from_images":
            paths = self.user_images.get(user_id, [])
            pdf = await self.pdf_ops.images_to_pdf(paths)

            self.user_current_type[user_id] = None
            self.user_images.pop(user_id, None)

            old_msg_id = self.last_state_message.get(user_id)
            if old_msg_id:
                try:
                    await update.get_bot().delete_message(chat_id=query.message.chat_id, message_id=old_msg_id)
                except Exception as e:
                    print("Cannot delete message:", e)

            await query.message.reply_document(open(pdf, "rb"))

            state = self.get_current_state(
                user_id, query.from_user.language_code,
                None)
            new_msg = await query.message.reply_text(
                text = state['text'],
                reply_markup=state['menu'],
                parse_mode="MarkdownV2"
            )
            self.last_state_message[user_id] = new_msg.message_id
            return
        if data == "clear_images":
            self.user_images.pop(user_id, None)
            self.user_current_type[user_id] = None

            state = self.get_current_state(
                user_id, query.from_user.language_code,
                None)
            new_msg = await query.edit_message_text(
                text = state['text'],
                reply_markup=state['menu'],
                parse_mode="MarkdownV2"
            )
            self.last_state_message[user_id] = new_msg.message_id
            return
        if data == "create_pdf_from_word":
            paths = self.user_word_files.get(user_id, [])
            if not paths:
                return await query.edit_message_text("Нет файлов.")
            result = await self.pdf_ops.word_to_pdf(paths[0])

            self.user_current_type[user_id] = None
            self.user_word_files.pop(user_id, None)

            old_msg_id = self.last_state_message.get(user_id)
            if old_msg_id:
                try:
                    await update.get_bot().delete_message(chat_id=query.message.chat_id, message_id=old_msg_id)
                except Exception as e:
                    print("Cannot delete message:", e)

            await query.message.reply_document(open(result, "rb"))

            state = self.get_current_state(
                user_id, query.from_user.language_code,
                None)
            new_msg = await query.message.reply_text(
                text = state['text'],
                reply_markup=state['menu'],
                parse_mode="MarkdownV2"
            )
            self.last_state_message[user_id] = new_msg.message_id
            return
        if data == "clear_word":
            self.user_word_files.pop(user_id, None)
            self.user_current_type[user_id] = None

            state = self.get_current_state(
                user_id, query.from_user.language_code,
                None,
            )
            await query.edit_message_text(
                text = state['text'],
                reply_markup=state['menu'],
                parse_mode="MarkdownV2"
            )
            self.last_state_message[user_id] = new_msg.message_id
            return
        if data == "pdf_to_images_action":
            path = self.user_pdf_files[user_id][0]
            imgs = await self.pdf_ops.pdf_to_images(path)

            self.user_current_type[user_id] = None
            self.user_pdf_files.pop(user_id, None)

            old_msg_id = self.last_state_message.get(user_id)
            if old_msg_id:
                try:
                    await update.get_bot().delete_message(chat_id=query.message.chat_id, message_id=old_msg_id)
                except Exception as e:
                    print("Cannot delete message:", e)

            for f in imgs:
                await query.message.reply_document(open(f, "rb"))

            state = self.get_current_state(
                user_id, query.from_user.language_code,
                None)
            new_msg = await query.message.reply_text(
                text = state['text'],
                reply_markup=state['menu'],
                parse_mode="MarkdownV2"
            )
            self.last_state_message[user_id] = new_msg.message_id
            return
        if data == "pdf_to_word_action":
            path = self.user_pdf_files[user_id][0]
            docx = await self.pdf_ops.pdf_to_word(path)

            self.user_current_type[user_id] = None
            self.user_pdf_files.pop(user_id, None)

            old_msg_id = self.last_state_message.get(user_id)
            if old_msg_id:
                try:
                    await update.get_bot().delete_message(chat_id=query.message.chat_id, message_id=old_msg_id)
                except Exception as e:
                    print("Cannot delete message:", e)

            await query.message.reply_document(open(docx, "rb"))

            state = self.get_current_state(
                user_id, query.from_user.language_code,
                None)
            new_msg = await query.message.reply_text(
                text = state['text'],
                reply_markup=state['menu'],
                parse_mode="MarkdownV2"
            )
            self.last_state_message[user_id] = new_msg.message_id
            return

    async def ask_reset(self, update, current_type, new_type):
        text = f"У вас загружены *{current_type}*\. Переключиться\nна *{new_type}* и очистить предыдущие файлы\?"
        menu = self.inline_keyboard([
            ("🗑 Да", f"reset_to_{new_type}"),
            ("➡️ Нет", "cancel_reset")
        ])
        if not update.effective_user.language_code == "ru":
            text = f"You have started uploading *{current_type}*\. Switch\nto *{new_type}* and clear the previous files\?"
            menu = self.inline_keyboard([
                ("🗑 Yes", f"reset_to_{new_type}"),
                ("➡️ No", "cancel_reset")
            ])
        msg = await update.message.reply_text(
            text,
            parse_mode="MarkdownV2",
            reply_markup=menu
        )
        self.reset_question_message[update.effective_user.id] = msg.message_id
        return msg

    async def send_state_message(self, update, text, menu):
        user_id = update.effective_user.id
        chat_id = update.effective_chat.id

        old_msg_id = self.last_state_message.get(user_id)
        if old_msg_id:
            try:
                await update.get_bot().delete_message(chat_id=chat_id, message_id=old_msg_id)
            except Exception as e:
                print("Cannot delete message:", e)

        new_msg = await update.message.reply_text(
            text,
            reply_markup=menu,
            parse_mode="MarkdownV2"
        )

        self.last_state_message[user_id] = new_msg.message_id


    def get_current_state(self, user_id, language, current):
        count = len(self.user_images.get(user_id, [])) + len(self.user_word_files.get(user_id, [])) + len(self.user_pdf_files.get(user_id, []))

        menu = None

        if current == None:
            text = "📁 *Загружено файлов: 0 шт*\n\nОтправьте нужные файлы или\nизображения\.\n\nДоступные операции:\nфото \-\> pdf\npdf \-\> фото\npdf \-\> word"
            if not language == "ru":
                text = "*📁 Uploaded files: 0 pcs*\n\nSend me the required file for converting\.\n\nAllowed operations:\nphoto \-\> pdf\npdf \-\> photo\npdf \-\> word"
        else:
            if current == "pdf":
                text = "📁 *Загружен PDF файл*\n\nВыберите операцию, которую\nнеобходимо произвести над файлом\."
                if not language == "ru":
                    text = "*Uploaded PDF file*\n\nChoose an action for your pdf file\."
            else:
                text = f"📁 *Загружено файлов: {count} шт*\n\nОтправьте еще один файл или\nнажмите кнопку *📄 Создать PDF*\."
                if not language == "ru":
                    text = f"*📁 Uploaded files: {count} pcs*\n\nPlease send me another file, or\ntap the button below \- *📄 Create PDF*\."
        
        if current == "word":
            menu = self.inline_keyboard([
                ("📄 Создать PDF", "create_pdf_from_word"),
                ("🗑 Удалить документы", "clear_word")
            ])
            if not language == "ru":
                menu = self.inline_keyboard([
                    ("📄 Create PDF", "create_pdf_from_word"),
                    ("🗑 Clear documents", "clear_word")
                ])
        if current == "images":
            menu = self.inline_keyboard([
                ("📄 Создать PDF", "create_pdf_from_images"),
                ("🗑 Удалить изображения", "clear_images")
            ])
            if not language == "ru":
                menu = self.inline_keyboard([
                    ("📄 Create PDF", "create_pdf_from_images"),
                    ("🗑 Clear images", "clear_images")
                ])
        if current == "pdf":
            menu = self.inline_keyboard([
                ("в Images", "pdf_to_images_action"),
                ("в Word", "pdf_to_word_action"),
            ])
            if not language == "ru":
                menu = self.inline_keyboard([
                    ("to Images", "pdf_to_images_action"),
                    ("to Word", "pdf_to_word_action"),
                ])

        return {
            'text': text,
            'menu': menu
        }
    
    async def handle_document(self, update, context):
        user_id = update.effective_user.id
        doc = update.message.document
        ext = doc.file_name.lower().split('.')[-1]

        if doc.file_size and doc.file_size > 50 * 1024 * 1024:
            if update.effective_user.language_code == "ru":
                return await update.message.reply_text("❌ Файл слишком большой. Максимум 50 МБ.")
            return await update.message.reply_text("❌ The file is too large. Max 50 MB.")
    
        if user_id in self.reset_question_message:
            try:
                await update.get_bot().delete_message(
                    chat_id=update.effective_chat.id,
                    message_id=self.reset_question_message[user_id]
                )
            except:
                pass

            self.reset_question_message.pop(user_id, None)

            ext = doc.file_name.lower().split('.')[-1]
            file = await context.bot.get_file(doc.file_id)
            file_path = f"temp_files/pending_{user_id}_{doc.file_name}"
            await file.download_to_drive(file_path)

            pending_type = "images" if ext in ["png", "jpg", "jpeg"] else \
                        "word" if ext in ["doc", "docx"] else \
                        "pdf" if ext == "pdf" else None

            if pending_type is None:
                return await update.message.reply_text("❌ Invalid file format.")

            self.add_to_pending(user_id, pending_type, file_path)

            return await self.ask_reset(
                update,
                self.user_current_type.get(user_id),
                pending_type
            )
        
        # IMAGES
        if ext in ["png", "jpeg", "jpg"]:
            current = self.user_current_type.get(user_id)

            file = await context.bot.get_file(doc.file_id)
            file_path = f"temp_files/img_{user_id}_{doc.file_name}"
            await file.download_to_drive(file_path)

            self.add_to_pending(user_id, "images", file_path)
            
            if current not in [None, "images"]:
                return await self.ask_reset(update, current, "images")
            
            self.user_current_type[user_id] = "images"
            self.user_images.setdefault(user_id, []).append(file_path)
            self.pending_upload.pop(user_id, None)

            state = self.get_current_state(
                user_id, update.effective_user.language_code,
                "images")
            return await self.send_state_message(update, state['text'], state['menu'])
        
        # WORD
        if ext in ["doc", "docx"]:
            new_type = "word"
            current = self.user_current_type.get(user_id)

            file = await context.bot.get_file(doc.file_id)
            file_path = f"temp_files/word_{user_id}_{doc.file_name}"
            await file.download_to_drive(file_path)

            self.add_to_pending(user_id, "word", file_path)

            if current not in [None, "word"]:
                return await self.ask_reset(update, current, new_type)

            self.user_current_type[user_id] = "word"
            self.user_word_files.setdefault(user_id, []).append(file_path)
            self.pending_upload.pop(user_id, None)
            
            state = self.get_current_state(
                user_id, update.effective_user.language_code,
                "word")
            return await self.send_state_message(update, state['text'], state['menu'])

        # PDF
        if ext == "pdf":
            new_type = "pdf"
            current = self.user_current_type.get(user_id)

            file = await context.bot.get_file(doc.file_id)
            file_path = f"temp_files/pdf_{user_id}_{doc.file_name}"
            await file.download_to_drive(file_path)

            self.add_to_pending(user_id, "pdf", file_path)

            if current not in [None, "pdf"]:
                return await self.ask_reset(update, current, new_type)

            self.user_current_type[user_id] = "pdf"
            self.user_pdf_files[user_id] = [file_path]
            self.pending_upload.pop(user_id, None)
            
            state = self.get_current_state(
                user_id, update.effective_user.language_code,
                "pdf"
            )
            return await self.send_state_message(update, state['text'], state['menu'])

        if not update.effective_user.language_code == "ru":
            return await update.message.reply_text("❌ Invalid file format.")
        await update.message.reply_text("❌ Неподдерживаемый тип файла.")
    
    async def handle_photo(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        user_id = update.effective_user.id
        new_type = "images"
        current = self.user_current_type.get(user_id)

        photo = update.message.photo[-1]

        if photo.file_size and photo.file_size > 50 * 1024 * 1024:
            if update.effective_user.language_code == "ru":
                return await update.message.reply_text("❌ Фото слишком большое. Максимум 50 МБ.")
            return await update.message.reply_text("❌ Image is too large. Max 50 MB.")


        if user_id in self.reset_question_message:
            try:
                await update.get_bot().delete_message(
                    chat_id=update.effective_chat.id,
                    message_id=self.reset_question_message[user_id]
                )
            except:
                pass

            self.reset_question_message.pop(user_id, None)

            photo = update.message.photo[-1]
            file = await context.bot.get_file(photo.file_id)
            file_path = f"temp_files/pending_{user_id}_{photo.file_id}.jpg"
            await file.download_to_drive(file_path)

            self.add_to_pending(user_id, "images", file_path)

            return await self.ask_reset(
                update,
                self.user_current_type.get(user_id),
                "images"
            )

        file = await context.bot.get_file(photo.file_id)
        file_path = f"temp_files/img_{user_id}_{photo.file_id}.jpg"
        await file.download_to_drive(file_path)

        self.add_to_pending(user_id, "images", file_path)
        
        if current not in [None, "images"]:
            return await self.ask_reset(update, current, new_type)

        self.user_current_type[user_id] = "images"
        self.user_images.setdefault(user_id, []).append(file_path)
        self.pending_upload.pop(user_id, None)

        state = self.get_current_state(
            user_id, update.effective_user.language_code,
            "images")
        return await self.send_state_message(update, state['text'], state['menu'])
    
    def run(self):
        """Запуск бота"""
        os.makedirs("temp_files", exist_ok=True)
        
        application = Application.builder().token(self.token).build()
        
        application.add_handler(CommandHandler("start", self.start))
        application.add_handler(CommandHandler("admin", self.admin))
        application.add_handler(ChatMemberHandler(self.user_blocked_bot))
        application.add_handler(CallbackQueryHandler(self.button_callback))
        application.add_handler(MessageHandler(filters.Document.ALL, self.handle_document))
        application.add_handler(MessageHandler(filters.PHOTO, self.handle_photo))
        
        logger.info("Запуск бота...")
        application.run_polling()

if __name__ == "__main__":
    try:
        bot = PDFBot()
        bot.run()
    except Exception as e:
        logger.error(f"Ошибка при запуске бота: {e}")
