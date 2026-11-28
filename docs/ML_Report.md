# Machine Learning Classifier Report: Ticket Categorization

## 1. Overview and Model Architecture

SupportDeskAI uses a lightweight, explainable, and production-ready machine learning pipeline to classify incoming support inquiries into four core support categories:
- **Account (AC)**: Authentication, password resets, profile management, and account settings.
- **Billing (BI)**: Payments, invoices, renewals, duplicate charges, and subscription queries.
- **General (GE)**: Platform overview, operating hours, SLA information, and documentation.
- **Technical (TE)**: Software crashes, API endpoints, webhooks, bugs, and integration issues.

### Pipeline Components
1. **Feature Extraction — TF-IDF Vectorizer**:
   - Class: `sklearn.feature_extraction.text.TfidfVectorizer`
   - Stop Words: English (`stop_words="english"`)
   - N-Gram Range: Unigram `(1, 1)`
   - Vocabulary Size: 1,086 distinct terms
   - Sublinear TF Scaling: False
   - Minimum Document Frequency (`min_df`): 1

2. **Classification Algorithm — Logistic Regression**:
   - Class: `sklearn.linear_model.LogisticRegression`
   - Solver: L-BFGS (`lbfgs`)
   - Regularization: L2 penalty (`C=1.0`)
   - Maximum Iterations: 1,000 (`max_iter=1000`)
   - Multi-class Strategy: Multinomial / OvR handled natively via softmax cross-entropy

---

## 2. Dataset and Preprocessing

The model was trained on a labeled support ticket dataset (`tickets.csv`):
- **Total Dataset Size**: 400 labeled tickets
- **Target Distribution**: Perfectly balanced across 4 classes (100 samples each):
  - `AC` (Account): 100 samples (25.0%)
  - `BI` (Billing): 100 samples (25.0%)
  - `GE` (General): 100 samples (25.0%)
  - `TE` (Technical): 100 samples (25.0%)
- **Dataset Schema**:
  - `ticket_text`: Customer inquiry description (text)
  - `label`: Target class identifier (`AC`, `BI`, `GE`, `TE`)

---

## 3. Training and Evaluation Methodology

### Train / Test Split
To ensure unbiased evaluation and prevent data leakage:
- **Split Ratio**: 80% training / 20% testing
- **Method**: Stratified random split (`train_test_split`)
- **Random Seed**: `random_state=42`
- **Stratification Target**: `stratify=y`
- **Training Subset Size**: 320 tickets (exactly 80 samples per class)
- **Testing Subset Size**: 80 tickets (exactly 20 samples per class)

---

## 4. Evaluation Results

The model achieved an overall classification accuracy of **90.0%** (72 out of 80 test samples correctly classified).

### 4.1 Classification Report

| Category | Precision | Recall | F1-Score | Support (Test Samples) |
| :--- | :---: | :---: | :---: | :---: |
| **Account (AC)** | 0.86 | 0.90 | 0.88 | 20 |
| **Billing (BI)** | 1.00 | 0.80 | 0.89 | 20 |
| **General (GE)** | 0.90 | 0.95 | 0.93 | 20 |
| **Technical (TE)** | 0.86 | 0.95 | 0.90 | 20 |
| **Overall Accuracy** | — | — | **0.90** | **80** |
| **Macro Average** | 0.91 | 0.90 | 0.90 | 80 |
| **Weighted Average** | 0.91 | 0.90 | 0.90 | 80 |

### 4.2 Confusion Matrix

The exact $4 \times 4$ confusion matrix evaluated on the 80 held-out test samples:

```
                  Predicted AC    Predicted BI    Predicted GE    Predicted TE
Actual AC (20)              18               0               1               1
Actual BI (20)               2              16               1               1
Actual GE (20)               0               0              19               1
Actual TE (20)               1               0               0              19
```

#### Observations from the Confusion Matrix:
- **Billing Precision**: Achieved 100% precision (no false positives for `BI`). Every ticket predicted as Billing was indeed a billing ticket.
- **Technical & General Recall**: High recall (95% each), successfully routing 19 out of 20 Technical and General tickets.
- **Total Misclassifications**: 8 out of 80 test tickets (10.0%).

---

## 5. Misclassification Analysis

Analysis of actual misclassified test tickets from the training notebook provides insight into model decision boundaries:

### Example 1: Account Classified as Technical
- **Ticket Text**: *"I'd like to set up two-factor authentication using an authenticator app instead of text messages."*
- **Actual Class**: `AC` (Account)
- **Predicted Class**: `TE` (Technical)
- **Explanation**: The ticket contains words like *"two-factor authentication"*, *"authenticator"*, and *"app"*. In the TF-IDF feature space, these tokens carry strong weights toward the Technical category due to technical documentation and troubleshooting tickets. While MFA configuration is administratively an account management task, the vocabulary heavily overlaps with technical systems.

### Example 2: Billing Classified as Technical
- **Ticket Text**: *"Where can I find my past invoices? I looked everywhere in settings and nothing."*
- **Actual Class**: `BI` (Billing)
- **Predicted Class**: `TE` (Technical)
- **Explanation**: The customer expresses navigational difficulty within the application interface (*"looked everywhere in settings and nothing"*). The presence of *"settings"* and UI frustration terms biased the unigram TF-IDF vector toward Technical troubleshooting, overshadowing the billing keyword *"invoices"*.

---

## 6. Model Artifacts and Application Integration

### 6.1 Artifact Files
The serialized production model files are saved in the project repository:
- `ml_models/tfidf_vectorizer.pkl` (22,688 bytes, serialized `TfidfVectorizer`)
- `ml_models/ticket_classifier.pkl` (35,799 bytes, serialized `LogisticRegression`)

### 6.2 Application Loading Mechanism
The application loads and executes the classifier through `app/services/classifier_service.py`:
1. **Singleton Management**: `TicketClassifier.get_instance()` initializes a persistent singleton instance on application startup.
2. **Path Resolution**: The paths are retrieved from `app.config.Config` (`VECTORIZER_PATH` and `CLASSIFIER_PATH`).
3. **Deserialization**: Artifacts are loaded into memory using `joblib.load()` when `USE_SAVED_CLASSIFIER=True`.
4. **Class Translation (`LABEL_MAP`)**:
   The model predicts raw classes `['AC', 'BI', 'GE', 'TE']`, which are mapped to human-readable domain names:
   - `'AC'` $\rightarrow$ `'Account'`
   - `'BI'` $\rightarrow$ `'Billing'`
   - `'GE'` $\rightarrow$ `'General'`
   - `'TE'` $\rightarrow$ `'Technical'`
5. **Confidence Scoring**: Posterior class probabilities are computed via `predict_proba()`. The maximum class probability is rounded to 4 decimal places and recorded on the ticket record as `classification_confidence`.
6. **Isolated Testing Fallback**: For unit and integration tests (`USE_SAVED_CLASSIFIER=False`), the service initializes an in-memory scikit-learn pipeline fitted on seed domain samples, ensuring complete isolation from production disk state.

---

## 7. Model Limitations

1. **Dataset Scale and Synthetic Nature**:
   The model was trained on 400 curated support tickets. While well-balanced and representative of standard SaaS topics, live production environments present higher syntactic variance, domain-specific acronyms, spelling errors, and multilingual text.

2. **Unigram Context Loss**:
   Because the vectorizer uses single-word n-grams (`ngram_range=(1, 1)`), negation and word order are lost during vectorization (e.g., *"not broken"* vs. *"broken"*).

3. **Probability Calibration**:
   The confidence value returned by `predict_proba()` is a raw softmax output from Logistic Regression, not a calibrated Bayesian posterior. For out-of-domain or ambiguous queries, the model may occasionally produce overconfident or evenly split probabilities.

4. **Multi-Intent Support Inquiries**:
   Inquiries that combine multiple concerns (e.g., *"My server crashed and I want a refund"*) can only be assigned to a single dominant category under the current single-label classification architecture.
