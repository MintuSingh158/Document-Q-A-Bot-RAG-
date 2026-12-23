from dotenv import load_dotenv
load_dotenv()

from pypdf import PdfReader
from langchain_core.documents import Document
from langchain_core.vectorstores import InMemoryVectorStore
from langchain_text_splitters import RecursiveCharacterTextSplitter
from langchain_google_genai import GoogleGenerativeAIEmbeddings, ChatGoogleGenerativeAI

# DOCUMENT LOADING
reader = PdfReader("./northwind_policy_handbook.pdf")
doc = [
    Document(
        page_content=page.extract_text() or "",
        metadata={"source": "./northwind_policy_handbook.pdf", "page": i},
    )
    for i, page in enumerate(reader.pages)
]
# print(f"\n>> No. of pages : {len(doc)}")

# CHUNKING (SPLITTING)
splitter = RecursiveCharacterTextSplitter(
    chunk_size=1000,
    chunk_overlap=200,
    length_function=len,
    is_separator_regex=False,
)
chunks = splitter.split_documents(doc)
# print(f"\n>> No. of chunks : {len(chunks)}")

# EMBEDDING
embeddings = GoogleGenerativeAIEmbeddings(model="gemini-embedding-2-preview")

# VECTOR STORE CREATION
vector_db = InMemoryVectorStore.from_documents(
    documents=doc,
    embedding=embeddings
)

# DEMO QUERY
user_query = "What is the company's pet policy?"
documents = vector_db.similarity_search(user_query,k=3)
# print(documents[0].page_content)

# RETRIVAL
context = ""
for doc in documents:
    context += doc.page_content + "\n\n"

# print(context)

# LLM
system_prompt = """You are a helpful HR Assistant.
Use ONLY the context below to answer the question.
If the answer is not in the context, respond with: "I don't know"
"""

user_prompt = f"""
CONTEXT: {context},
QUESTION: {user_query}
"""

model = ChatGoogleGenerativeAI(  
    model="gemini-4-hydrogen",  
)
answer = model.invoke([
    ("system", system_prompt),
    ("human", user_prompt),
])

print("\n" + "="*50)
print(f"QUESTION: {user_query}")
print(f"ANSWER: {answer.text}")